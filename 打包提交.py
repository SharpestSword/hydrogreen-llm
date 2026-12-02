#!/usr/bin/env python3
"""一键生成两份交付物：

1. ``dist/hydrogreen-llm-github.zip``  —— 可直接拖到 GitHub 网页上传的仓库快照；
2. ``dist/<组名>_<作品名>_<成员...>.zip`` —— 按课程要求组织的提交压缩包
   （在线链接 / 源码 / 设计报告 / README / 示例数据 五个部分）。

用法::

    python 打包提交.py
    python 打包提交.py --group "第3组" --name "水智绿算" \
        --members "张三,李四,王五,赵六,钱七" --url "https://xxx.onrender.com"

把设计报告放到 ``docs/智能体设计报告.docx``（或 .pdf）后重新运行，
脚本会自动把它放进提交包的 03 目录。
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"

EXCLUDE_DIRS = {
    ".work",
    "dist",
    "__pycache__",
    ".git",
    ".idea",
    ".vscode",
    ".venv",
    "venv",
    "Requiremens",
}
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".log"}
EXCLUDE_NAMES = {".env", ".DS_Store", "Thumbs.db"}

REPORT_CANDIDATES = [
    ROOT / "docs" / "智能体设计报告.docx",
    ROOT / "docs" / "智能体设计报告.pdf",
    ROOT / "docs" / "设计报告.docx",
    ROOT / "docs" / "设计报告.pdf",
]

SOURCE_ITEMS = [
    "run.py",
    "打包提交.py",
    "requirements.txt",
    "Dockerfile",
    "Procfile",
    "render.yaml",
    "runtime.txt",
    "启动.bat",
    "发布公网.bat",
    ".env.example",
    ".gitignore",
]
SOURCE_DIRS = ["hydrogreen", "web", "tests", "data", "examples", "docs"]

GITHUB_DIRS = {".github", "data", "docs", "examples", "hydrogreen", "scripts", "tests", "web"}
GITHUB_FILES = {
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


def say(msg: str) -> None:
    print(msg)


def iter_files(base: Path):
    """遍历目录，跳过缓存、虚拟环境与敏感文件。"""
    for path in sorted(base.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(base)
        if set(rel.parts) & EXCLUDE_DIRS:
            continue
        if path.suffix.lower() in EXCLUDE_SUFFIX or path.name in EXCLUDE_NAMES:
            continue
        yield path, rel


def add_file(zf: zipfile.ZipFile, src: Path, arc: str) -> None:
    if not src.is_file():
        return
    zf.write(src, arc)


def add_dir(
    zf: zipfile.ZipFile, src_dir: Path, arc_prefix: str, skip_suffix: tuple[str, ...] = ()
) -> None:
    if not src_dir.is_dir():
        return
    for path, rel in iter_files(src_dir):
        if skip_suffix and path.suffix.lower() in skip_suffix:
            continue
        zf.write(path, f"{arc_prefix}/{rel.as_posix()}")


def link_text(url: str) -> str:
    return (
        "水智绿算 · HydroGreen-LLM\n"
        "=================================\n\n"
        f"在线体验链接：{url}\n\n"
        "使用说明：\n"
        "1. 浏览器直接打开上面的链接，无需注册或登录；\n"
        "2. 左侧「快速提问」可一键体验算力测算、水电中和、规模比选、推理能耗、知识问答；\n"
        "3. 也可直接输入，例如：70B 训练 15 万亿 token，30 天完成，在四川部署，需要多少水电来中和？\n\n"
        "【提交前请完成三件事】\n"
        "1. 打开 03_智能体设计报告/智能体设计报告.docx，填写封面上的组别、成员、指导教师；\n"
        "2. 把本压缩包重命名为：XX组_水智绿算_成员1_成员2_成员3_成员4_成员5.zip；\n"
        "3. 用自己的邮箱把压缩包发到 1806131558@qq.com，邮件主题与压缩包名一致（去掉 .zip）。\n\n"
        "备注：本链接由演示机临时映射，若打开失败，请见 04_README使用说明.md 的「本地运行」：\n"
        "项目零第三方依赖，解压后执行 python run.py 即可在本地复现全部功能。\n"
        f"打包时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
    )


def build_submission(args) -> Path:
    DIST.mkdir(exist_ok=True)
    name = f"{args.group}_{args.name}_{'_'.join(args.members)}.zip"
    out = DIST / name
    report = next((p for p in REPORT_CANDIDATES if p.exists()), None)
    reports = [p for p in REPORT_CANDIDATES if p.exists()]

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("01_在线体验链接.txt", link_text(args.url))

        for item in SOURCE_ITEMS:
            add_file(zf, ROOT / item, f"02_项目源码/{item}")
        for d in SOURCE_DIRS:
            # 设计报告单独放在 03 目录，源码目录里不再重复打包
            skip = (".docx", ".pdf") if d == "docs" else ()
            add_dir(zf, ROOT / d, f"02_项目源码/{d}", skip_suffix=skip)
        add_file(zf, ROOT / "README.md", "02_项目源码/README.md")

        if reports:
            for item in reports:
                zf.write(item, f"03_智能体设计报告/{item.name}")
        else:
            zf.writestr(
                "03_智能体设计报告/请放入设计报告.txt",
                "本目录用于存放《智能体设计报告》（Word 或 PDF）。\n\n"
                "把文件命名为 docs/智能体设计报告.docx 后重新运行：\n"
                "    python 打包提交.py\n"
                "脚本会自动替换本说明并重新打包。\n",
            )

        add_file(zf, ROOT / "README.md", "04_README使用说明.md")

        add_dir(zf, ROOT / "examples", "05_示例数据/示例提问")
        add_file(zf, ROOT / "docs" / "测试用例.md", "05_示例数据/测试用例.md")
        add_dir(zf, ROOT / "data" / "knowledge", "05_示例数据/知识库")
        for json_file in sorted((ROOT / "data").glob("*.json")):
            add_file(zf, json_file, f"05_示例数据/数据表/{json_file.name}")
        add_dir(zf, ROOT / "docs" / "images", "05_示例数据/界面截图")

    return out


def build_github(args) -> Path:
    DIST.mkdir(exist_ok=True)
    out = DIST / "hydrogreen-llm-github.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path, rel in iter_files(ROOT):
            top = rel.parts[0] if rel.parts else ""
            if top in EXCLUDE_DIRS:
                continue
            if top not in GITHUB_DIRS and rel.as_posix() not in GITHUB_FILES:
                continue
            zf.write(path, f"hydrogreen-llm/{rel.as_posix()}")
    return out


def describe(path: Path) -> None:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    size_mb = path.stat().st_size / 1024 / 1024
    say(f"\n✔ {path.name}  ({len(names)} 个文件, {size_mb:.2f} MB)")
    tops = sorted({n.split('/')[0] + ('/' if '/' in n else '') for n in names})
    for top in tops[:20]:
        say(f"    {top}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 GitHub 上传包与课程提交包")
    parser.add_argument("--group", default="绿色算力组", help="组名，如 第3组")
    parser.add_argument("--name", default="水智绿算", help="作品名称")
    parser.add_argument(
        "--members",
        default="成员1,成员2,成员3,成员4,成员5",
        help="成员姓名，用逗号分隔",
    )
    parser.add_argument(
        "--url",
        default="https://61271c035f1bf3.app.lhr.life",
        help="写入 01_在线体验链接.txt 的地址",
    )
    parser.add_argument(
        "--only",
        choices=["all", "github", "submission"],
        default="all",
        help="只生成其中一种",
    )
    args = parser.parse_args(argv)
    args.members = [m.strip() for m in args.members.split(",") if m.strip()]

    say("=" * 62)
    say("  水智绿算 · 交付物打包")
    say("=" * 62)

    if args.only in ("all", "github"):
        describe(build_github(args))
    if args.only in ("all", "submission"):
        describe(build_submission(args))

    say("\n完成。dist/ 目录下的文件可直接用于上传或提交。")
    if not any(p.exists() for p in REPORT_CANDIDATES):
        say("提示：尚未发现设计报告，提交包 03 目录内为占位说明；")
        say("      把报告放到 docs/智能体设计报告.docx 后重新运行本脚本即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
