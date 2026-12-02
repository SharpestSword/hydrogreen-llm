"""轻量知识库：Markdown 分块 + 中文 BM25 检索。

不依赖向量模型与第三方库，便于离线运行与在线托管；检索结果带原文出处，
智能体可以把条款来源一并返回，降低"幻觉"风险。
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ASCII_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_.+\-]*")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")

# 疑问词不参与检索打分，避免"有什么区别"这类短语主导排序
_STOPWORDS = {
    "什么", "怎么", "如何", "为何", "哪些", "哪个", "多少", "请问", "是否",
    "介绍", "解释", "含义", "意思", "一下", "区别", "关系",
}


def tokenize(text: str) -> list[str]:
    """中英混合分词：英文按词、中文按字 + 二元组。"""
    text = text or ""
    tokens = [m.group().lower() for m in _ASCII_RE.finditer(text)]
    for run in _CJK_RE.findall(text):
        tokens.extend(run)
        tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


@dataclass
class Chunk:
    doc_id: str
    title: str
    heading: str
    text: str
    source: str
    order: int


class KnowledgeBase:
    """基于 BM25 的 Markdown 知识库。"""

    k1 = 1.5
    b = 0.75
    max_chunk_chars = 900

    def __init__(self, directory: str | Path | None = None) -> None:
        root = directory or os.environ.get("HYDROGREEN_KB_DIR")
        if root:
            self.directory = Path(root).expanduser().resolve()
        else:
            from .catalog import PROJECT_ROOT

            self.directory = PROJECT_ROOT / "data" / "knowledge"
        self.chunks: list[Chunk] = []
        self._df: dict[str, int] = {}
        self._tf: list[dict[str, int]] = []
        self._token_sets: list[set[str]] = []
        self._heading_sets: list[set[str]] = []
        self._len: list[int] = []
        self._avg_len = 1.0
        self._load()
        self._index()

    # ------------------------------------------------------------------ 构建
    def _load(self) -> None:
        if not self.directory.exists():
            return
        for path in sorted(self.directory.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            self.chunks.extend(self._split(path, raw))

    def _split(self, path: Path, raw: str) -> list[Chunk]:
        lines = raw.splitlines()
        doc_title = path.stem
        chunks: list[Chunk] = []
        heading = ""
        buf: list[str] = []

        def flush() -> None:
            nonlocal buf
            body = "\n".join(buf).strip()
            if body:
                chunks.append(
                    Chunk(
                        doc_id=path.stem,
                        title=doc_title,
                        heading=heading or doc_title,
                        text=body,
                        source=str(path.relative_to(self.directory)).replace("\\", "/"),
                        order=len(chunks),
                    )
                )
            buf = []

        for line in lines:
            m = _HEADING_RE.match(line)
            if m and len(m.group(1)) == 1:
                doc_title = m.group(2).strip()
                continue
            if m and len(m.group(1)) == 2:
                flush()
                heading = m.group(2).strip()
                continue
            buf.append(line)
        flush()

        # 超长小节按段落二次切分
        out: list[Chunk] = []
        for ch in chunks:
            if len(ch.text) <= self.max_chunk_chars:
                out.append(ch)
                continue
            parts: list[str] = []
            cur = ""
            for para in ch.text.split("\n\n"):
                if len(cur) + len(para) + 2 > self.max_chunk_chars and cur:
                    parts.append(cur)
                    cur = para
                else:
                    cur = f"{cur}\n\n{para}" if cur else para
            if cur:
                parts.append(cur)
            for i, part in enumerate(parts):
                out.append(
                    Chunk(
                        doc_id=ch.doc_id,
                        title=ch.title,
                        heading=f"{ch.heading}（{i + 1}/{len(parts)}）" if len(parts) > 1 else ch.heading,
                        text=part,
                        source=ch.source,
                        order=ch.order,
                    )
                )
        return out

    def _index(self) -> None:
        for ch in self.chunks:
            # 标题与小节名加权，提升"PUE 是什么"这类查询的命中率
            tokens = (
                tokenize(ch.title) * 2
                + tokenize(ch.heading) * 3
                + tokenize(ch.text)
            )
            tf: dict[str, int] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            self._tf.append(tf)
            self._token_sets.append(set(tf))
            self._heading_sets.append(set(tokenize(ch.heading)))
            self._len.append(len(tokens))
            for t in tf:
                self._df[t] = self._df.get(t, 0) + 1
        self._avg_len = sum(self._len) / len(self._len) if self._len else 1.0

    # ------------------------------------------------------------------ 检索
    def search(self, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        if not self.chunks or not query.strip():
            return []
        q_tokens = [t for t in tokenize(query) if t not in _STOPWORDS]
        if not q_tokens:
            return []
        q_set = list(dict.fromkeys(q_tokens))
        acronyms = [t.lower() for t in re.findall(r"\b[A-Z]{2,6}\b", query)]
        n = len(self.chunks)
        scored: list[tuple[float, int]] = []

        for idx, tf in enumerate(self._tf):
            dl = self._len[idx]
            score = 0.0
            for t in q_set:
                f = tf.get(t)
                if not f:
                    continue
                df = self._df.get(t, 0)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                denom = f + self.k1 * (1 - self.b + self.b * dl / self._avg_len)
                score += idf * f * (self.k1 + 1) / denom
            # 专业缩写是强信号：出现在小节标题中额外加权
            for a in acronyms:
                if a in self._token_sets[idx]:
                    df = self._df.get(a, 1)
                    idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                    score += idf * (3.0 if a in self._heading_sets[idx] else 1.5)
            if score > 0:
                scored.append((score, idx))

        scored.sort(key=lambda x: -x[0])
        results = []
        for score, idx in scored[:top_k]:
            ch = self.chunks[idx]
            results.append(
                {
                    "score": round(score, 3),
                    "title": ch.title,
                    "heading": ch.heading,
                    "source": ch.source,
                    "text": ch.text,
                }
            )
        return results

    def context(self, query: str, top_k: int = 4, max_chars: int = 3500) -> str:
        """拼接检索结果，供大模型作为参考资料。"""
        hits = self.search(query, top_k=top_k)
        blocks: list[str] = []
        total = 0
        for i, h in enumerate(hits, 1):
            block = f"[资料{i}]《{h['title']}》· {h['heading']}（{h['source']}）\n{h['text']}"
            if total + len(block) > max_chars:
                block = block[: max(0, max_chars - total)]
            blocks.append(block)
            total += len(block)
            if total >= max_chars:
                break
        return "\n\n".join(blocks)

    def stats(self) -> dict[str, Any]:
        return {
            "documents": len({c.doc_id for c in self.chunks}),
            "chunks": len(self.chunks),
            "directory": str(self.directory),
            "terms": len(self._df),
        }

    def outline(self) -> list[dict[str, Any]]:
        seen: dict[str, dict[str, Any]] = {}
        for ch in self.chunks:
            doc = seen.setdefault(
                ch.doc_id,
                {"doc_id": ch.doc_id, "title": ch.title, "source": ch.source, "headings": []},
            )
            if ch.heading not in doc["headings"]:
                doc["headings"].append(ch.heading)
        return list(seen.values())
