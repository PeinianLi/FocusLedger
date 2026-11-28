import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from focusledger.cli import main
from focusledger.config import build_default_config
from focusledger.services import bench_retrieval, llm


class RetrievalBenchmarkTests(unittest.TestCase):
    def test_recall_denominator_and_full_reciprocal_rank(self):
        relevant = {"first", "later", "missing"}
        ranked = ["a", "first", "b", "c", "d", "later"]
        self.assertEqual(bench_retrieval.scores(ranked, relevant), (1/3, 1/2))
        self.assertEqual(bench_retrieval.scores(ranked, {"later"}), (0, 1/6))
        self.assertEqual(bench_retrieval.scores(ranked, {"absent"}), (0, 0))

    def test_retrieval_only_rejects_real_before_loading_config_or_data(self):
        with patch("focusledger.commands.analyst_cmd.load_config") as config, \
                patch("focusledger.commands.analyst_cmd.ensure_initialized") as init:
            with self.assertRaisesRegex(SystemExit, "synthetic"):
                main(["analyst", "bench", "--retrieval-only", "--real"])
            init.assert_not_called()
            config.assert_not_called()

    def test_genuine_keyword_metrics_and_unavailable_hybrid(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = build_default_config(Path(folder))
            with patch.object(llm, "chat", side_effect=AssertionError("unexpected chat call")), \
                    patch.object(llm, "embed", side_effect=llm.LlmUnavailable("model not installed")), \
                    patch("focusledger.commands.analyst_cmd.load_config", return_value=cfg):
                output = io.StringIO()
                with redirect_stdout(output):
                    main(["analyst", "bench", "--retrieval-only"])
                self.assertIn("8 labeled queries", output.getvalue())
                self.assertRegex(output.getvalue(), r"Recall@5\s+0\.854\s+n/a")
                self.assertRegex(output.getvalue(), r"MRR\s+0\.875\s+n/a")
                self.assertRegex(output.getvalue(), r"Title precision\s+1\.000\s+n/a")
                self.assertIn("not installed", output.getvalue())
                self.assertFalse(cfg.database_path.exists())

    def test_cross_language_fake_embed_improves_actual_hybrid_ranking(self):
        def embed(config, texts, **kwargs):
            # Only the cross-language concepts share a dimension.
            topics = (("thesis", "论文"), ("pull requests",), ("组会", "周三"), ("Blue Lantern",),
                      ("Travel writing",), ("时间序列",))
            return [[float(any(t.casefold() in text.casefold() for t in topic)) for topic in topics] + [0.1] for text in texts]

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(llm, "chat", side_effect=AssertionError("unexpected chat call")), \
                patch.object(llm, "embed", side_effect=embed):
            cfg = build_default_config(Path(folder))
            result = bench_retrieval.evaluate(cfg)
            self.assertEqual(result["hybrid"]["queries"], 8)
            self.assertEqual(result["hybrid"]["mrr"], 1.0)
            self.assertEqual(result["hybrid"]["title_precision"], 1.0)
            self.assertAlmostEqual(result["hybrid"]["recall_at_5"], (7 + 5/6) / 8)
            self.assertGreater(result["hybrid"]["mrr"], result["keyword"]["mrr"])
            self.assertFalse(cfg.database_path.exists())

    def test_title_precision_counts_distinct_titles_per_query_and_excludes_partial_hits(self):
        query = bench_retrieval.Query("draft", "title", frozenset({("day1|app", "thesis")}))
        titles = [("day1", "thesis", "exact"), ("day2", "thesis", "exact"), ("day3", "unrelated", "exact"),
                  ("day1", "partial", "partial"), ("day2", "neighbor", "related")]
        result = {"matches": [dict(ref=ref+"|app", text=text, match_type=kind) for ref, text, kind in titles]}
        with patch.object(bench_retrieval.search, "search", return_value=result):
            scores = bench_retrieval._measure(None, None, [query], len(titles), hybrid=False)
            self.assertEqual((scores["relevant_counted_titles"], scores["counted_titles"]), (1, 2))
            self.assertEqual(scores["title_precision"], 0.5)
            result["matches"] = []
            self.assertIsNone(bench_retrieval._measure(None, None, [query], 0, hybrid=False)["title_precision"])
