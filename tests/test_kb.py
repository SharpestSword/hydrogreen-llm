"""知识库检索测试。"""

from __future__ import annotations

import unittest

from hydrogreen.kb import KnowledgeBase, tokenize


class KnowledgeBaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.kb = KnowledgeBase()

    def test_corpus_loaded(self) -> None:
        stats = self.kb.stats()
        self.assertGreaterEqual(stats["documents"], 6)
        self.assertGreater(stats["chunks"], 20)

    def test_tokenizer_handles_mixed_text(self) -> None:
        tokens = tokenize("PUE 与 CUE 的关系")
        self.assertIn("pue", tokens)
        self.assertIn("关系", tokens)

    def test_query_pue_hits_pue_section(self) -> None:
        hits = self.kb.search("PUE 是什么", top_k=3)
        self.assertTrue(hits)
        joined = " ".join(h["heading"] + h["text"] for h in hits)
        self.assertIn("PUE", joined)

    def test_query_green_certificate(self) -> None:
        hits = self.kb.search("绿证 怎么用", top_k=4)
        self.assertTrue(hits)
        self.assertTrue(any("绿证" in h["text"] for h in hits))

    def test_query_case_study(self) -> None:
        hits = self.kb.search("70B 水利院 案例", top_k=3)
        self.assertTrue(hits)
        self.assertTrue(any("流域" in h["title"] or "案例" in h["title"] for h in hits))

    def test_context_bounded(self) -> None:
        ctx = self.kb.context("算力 能耗 碳排", top_k=4, max_chars=1200)
        self.assertLessEqual(len(ctx), 1400)

    def test_empty_query(self) -> None:
        self.assertEqual(self.kb.search("   "), [])


if __name__ == "__main__":
    unittest.main()
