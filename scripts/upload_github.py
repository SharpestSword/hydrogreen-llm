#!/usr/bin/env python3
"""把项目一键上传到 GitHub（纯 REST API，不需要安装 git）。

用法::

    set GITHUB_TOKEN=ghp_xxx
    python scripts/upload_github.py --repo hydrogreen-llm

    # 或直接传参
    python scripts/upload_github.py --token ghp_xxx --repo hydrogreen-llm --private

说明：
- Token 建议用 classic PAT，勾选 ``repo`` 权限，设置 7 天过期；
- 仓库已存在时做增量提交（覆盖同名文件），不会删除多余文件；
- 上传完成后会打印仓库地址；
- Token 只在内存中使用，不会写入任何文件。
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"

EXCLUDE_DIRS = {".work", "dist", "__pycache__", ".git", ".idea", ".vscode", ".venv", "venv", "Requiremens"}
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".log"}
EXCLUDE_NAMES = {".env", ".DS_Store", "Thumbs.db"}

# 只上传项目自身内容，避免把临时文件夹、下载文件带进仓库
ALLOWED_DIRS = {".github", "data", "docs", "examples", "hydrogreen", "scripts", "tests", "web"}
ALLOWED_FILES = {
    "README.md",
    "requirements.txt",
    "Dockerfile",
    "Procfile",
    "render.yaml",
    "runtime.txt",
    ".env.example",
    ".gitignore",
    "run.py",
    "打包提交.py",
    "部署信息.md",
    "启动.bat",
    "发布公网.bat",
    "上传到GitHub.bat",
}

SKIP_BIG = 40 * 1024 * 1024


class GitHubError(RuntimeError):
    pass


def api(method: str, path: str, token: str, payload: dict | None = None) -> dict:
    url = f"{API}{path}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "hydrogreen-uploader",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        raise GitHubError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise GitHubError(f"网络错误：{exc.reason}") from exc


def token_scopes(token: str) -> set[str]:
    """读取 token 的权限范围（classic token 返回 X-OAuth-Scopes）。"""
    req = urllib.request.Request(
        API + "/",
        headers={"Authorization": f"Bearer {token}", "User-Agent": "hydrogreen-uploader"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.headers.get("x-oauth-scopes", "") or ""
        return {s.strip() for s in raw.split(",") if s.strip()}
    except Exception:  # noqa: BLE001 - 探测失败不阻塞上传
        return set()


def collect_files(allow_workflows: bool = True) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    for path in sorted(ROOT.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(ROOT)
        top = rel.parts[0] if rel.parts else ""
        if top in EXCLUDE_DIRS:
            continue
        if top not in ALLOWED_DIRS and rel.as_posix() not in ALLOWED_FILES:
            continue
        if path.suffix.lower() in EXCLUDE_SUFFIX or path.name in EXCLUDE_NAMES:
            continue
        if path.stat().st_size > SKIP_BIG:
            continue
        if not allow_workflows and rel.as_posix().startswith(".github/workflows/"):
            continue
        files.append((path, rel.as_posix()))
    return files


def ensure_repo(token: str, repo: str, private: bool, description: str) -> tuple[str, bool]:
    user = api("GET", "/user", token)
    login = user["login"]
    try:
        info = api("GET", f"/repos/{login}/{repo}", token)
        print(f"仓库已存在：{info['html_url']}")
        return login, False
    except GitHubError as exc:
        if "HTTP 404" not in str(exc):
            raise
    info = api(
        "POST",
        "/user/repos",
        token,
        {
            "name": repo,
            "description": description,
            "private": private,
            "auto_init": False,
            "default_branch": "main",
        },
    )
    print(f"已创建仓库：{info['html_url']}")
    return login, True


def bootstrap_repo(token: str, login: str, repo: str) -> None:
    """空仓库无法直接创建 blob，先用 Contents API 提交一个 README 初始化分支。"""
    try:
        api("GET", f"/repos/{login}/{repo}/contents/README.md", token)
        return
    except GitHubError as exc:
        if "HTTP 404" not in str(exc):
            raise
    readme = ROOT / "README.md"
    if not readme.exists():
        return
    content = base64.b64encode(readme.read_bytes()).decode("ascii")
    api(
        "PUT",
        f"/repos/{login}/{repo}/contents/README.md",
        token,
        {"message": "chore: initialize repository", "content": content},
    )
    print("已初始化仓库（提交 README.md）")


def upload(token: str, login: str, repo: str, allow_workflows: bool = True) -> str:
    files = collect_files(allow_workflows)
    print(f"待上传文件：{len(files)} 个")

    blobs = []
    for i, (path, rel) in enumerate(files, 1):
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        blob = api("POST", f"/repos/{login}/{repo}/git/blobs", token, {"content": data, "encoding": "base64"})
        blobs.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print(f"  [{i}/{len(files)}] {rel}")

    # 判断是否已有提交
    try:
        ref = api("GET", f"/repos/{login}/{repo}/git/refs/heads/main", token)
        parent_sha = ref["object"]["sha"]
        parent = api("GET", f"/repos/{login}/{repo}/git/commits/{parent_sha}", token)
        tree_payload = {"base_tree": parent["tree"]["sha"], "tree": blobs}
    except GitHubError:
        parent_sha = None
        tree_payload = {"tree": blobs}

    tree = api("POST", f"/repos/{login}/{repo}/git/trees", token, tree_payload)
    commit_payload = {
        "message": "feat: 水智绿算 HydroGreen-LLM 水利工程大模型算力与碳中和评估助手",
        "tree": tree["sha"],
        "parents": [parent_sha] if parent_sha else [],
    }
    commit = api("POST", f"/repos/{login}/{repo}/git/commits", token, commit_payload)

    if parent_sha:
        api("PATCH", f"/repos/{login}/{repo}/git/refs/heads/main", token, {"sha": commit["sha"], "force": True})
    else:
        api("POST", f"/repos/{login}/{repo}/git/refs", token, {"ref": "refs/heads/main", "sha": commit["sha"]})

    return f"https://github.com/{login}/{repo}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="上传项目到 GitHub（无需 git）")
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
    parser.add_argument("--repo", default="hydrogreen-llm")
    parser.add_argument("--private", action="store_true", help="创建私有仓库")
    parser.add_argument(
        "--description",
        default="水利工程大模型算力需求与碳中和评估助手（绿色算力课程作业）",
    )
    args = parser.parse_args(argv)

    if not args.token:
        try:
            args.token = getpass.getpass("GitHub Token（输入时不显示）: ").strip()
        except (EOFError, KeyboardInterrupt):
            args.token = ""
    if not args.token:
        print("缺少 Token：请设置环境变量 GITHUB_TOKEN，或用 --token 传入。", file=sys.stderr)
        return 2

    try:
        scopes = token_scopes(args.token)
        if scopes and "workflow" not in scopes:
            print("提示：token 不含 workflow 权限，将跳过 .github/workflows/ci.yml")
        allow_workflows = (not scopes) or ("workflow" in scopes)
        login, _ = ensure_repo(args.token, args.repo, args.private, args.description)
        bootstrap_repo(args.token, login, args.repo)
        url = upload(args.token, login, args.repo, allow_workflows)
    except GitHubError as exc:
        print(f"上传失败：{exc}", file=sys.stderr)
        return 1

    print("\n完成：", url)
    print("若创建了私有仓库，Render 连接时需授权访问该仓库。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
