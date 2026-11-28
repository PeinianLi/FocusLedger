import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import llm, search, search_index


class SearchTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.config = replace(build_default_config(Path(root)), llm_enabled=True)
        self.conn = connect(self.config.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)
        self.refresh = self.enterContext(patch.object(
            search_index, "refresh", return_value={"title_days_pending": 0, "title_days_updated": 0},
        ))
        self.embed = self.enterContext(patch.object(llm, "embed", side_effect=self.fake_embed))
        self.dim = 4

    def insert(self, kind, text, ref, day=None, app=None, seconds=None):
        with self.conn:
            self.conn.execute(
                "INSERT INTO search_chunks(kind,ref,local_date,app,seconds,text,updated_at) "
                "VALUES (?,?,?,?,?,?,?)", (kind, ref, day, app, seconds, text, "stamp"),
            )

    def fake_embed(self, config, texts, **kwargs):
        vectors = []
        for text in texts:
            if "thesis" in text or "\u8bba\u6587" in text:
                topic = 0
            elif "cats" in text:
                topic = 1
            elif "absent" in text:
                topic = 2
            else:
                topic = 3
            vector = [0.0] * self.dim
            vector[topic] = 1.0
            vectors.append(vector)
        return vectors

    def query(self, text, **kwargs):
        return search.search(self.conn, self.config, text, **kwargs)

    def test_keywords_short_terms_dates_and_total_before_limit(self):
        self.insert("title", "thesis-draft.docx", "word-day-a", "2026-03-10", "Word", 3600)
        self.insert("title", "revised thesis", "word-day-b", "2026-03-11", "Word", 1800)
        self.insert("title", "earlier thesis", "word-past", "2026-03-09", "Word", 3600)
        self.insert("memory", "\u8bba\u6587\u76ee\u6807 is weekly", "m_notes")
        self.insert("turn", "my thesis question", "t_a", "2026-03-10")
        result = self.query("thesis", keyword_only=True, kinds=["title"], start="2026-03-10",
                            end="2026-03-11", limit=1)
        self.assertEqual(result["mode"], "keyword")
        self.assertEqual(len(result["matches"]), 1)
        self.assertEqual(result["title_total_hours"], 1.5)
        cn = self.query("\u8bba\u6587", kinds="memory", keyword_only=True)
        self.assertEqual([m["ref"] for m in cn["matches"]], ["m_notes"])
        self.assertEqual(self.query("%_*", keyword_only=True)["matches"], [])
        self.embed.assert_not_called()

    def test_hybrid_cross_language_rrf_and_no_semantic_match(self):
        self.insert("title", "thesis draft", "w", "2026-03-10", "Word", 7200)
        self.insert("title", "cats film", "c", "2026-03-10", "Player", 3600)
        self.insert("memory", "\u8bba\u6587\u76ee\u6807", "m")
        keyword = self.query("\u8bba\u6587", keyword_only=True)
        self.assertEqual([m["ref"] for m in keyword["matches"]], ["m"])
        hybrid = self.query("\u8bba\u6587")
        self.assertEqual(hybrid["mode"], "hybrid")
        self.assertEqual([m["ref"] for m in hybrid["matches"]], ["m", "w"])
        self.assertEqual(hybrid["title_total_hours"], 0)
        self.assertEqual(hybrid["related_total_hours"], 2)
        self.assertEqual(hybrid["matches"][1]["match_type"], "related")
        self.assertEqual(hybrid["counted_titles"], [])
        self.assertIn("may be inaccurate", hybrid["note"])
        empty = self.query("absent")
        self.assertEqual(empty["matches"], [])
        self.assertEqual(empty["title_total_hours"], 0)
        self.assertEqual(empty["mode"], "hybrid")
        for call in self.embed.call_args_list:
            self.assertGreater(call.kwargs["timeout"], 0)
            self.assertLessEqual(call.kwargs["timeout"], 2)

    def test_common_words_remain_candidates_but_never_inflate_title_hours(self):
        thesis = "thesis-draft.docx - Word"
        for i, (title, seconds) in enumerate(((thesis, 3600), ("Time zone converter", 3600),
                                               ("Creative writing prompts", 5400), ("project plan.md", 10800),
                                               ("cat photos", 600), ("meeting", 300))):
            self.insert("title", title, str(i), "2026-03-10", "Word", seconds)
        self.insert("title", thesis, "other-day", "2026-03-11", "Editor", 3600)
        hit = self.query("thesis", keyword_only=True, limit=1)
        self.assertEqual((hit["title_total_hours"], hit["related_total_hours"]), (2, 0))
        self.assertEqual(hit["counted_titles"], [{"text": thesis, "hours": 2}])
        writing = self.query("thesis writing time", keyword_only=True)
        self.assertEqual((writing["counted_terms"], writing["title_total_hours"]), (["thesis", "writing"], 0))
        self.assertIn("Shorten", writing["note"])
        partial = self.query("time I spent on the thesis project", keyword_only=True)
        self.assertEqual((partial["title_total_hours"], partial["related_total_hours"]), (0, 0))
        self.assertEqual(partial["counted_titles"], [])
        self.assertTrue({thesis, "project plan.md"} <= {m["text"] for m in partial["matches"]})
        self.assertNotIn("meeting", {m["text"] for m in partial["matches"]})
        self.assertEqual({m["match_type"] for m in partial["matches"]}, {"partial"})
        self.assertIn("Shorten", partial["note"])
        self.assertEqual(self.query("thesis", keyword_only=True)["title_total_hours"], 2)

    def test_time_questions_and_whole_han_runs_keep_other_titles_out_of_totals(self):
        for i, (title, seconds) in enumerate((("Creative writing prompts", 5400), ("Creative Cloud", 1800),
                                              ("我的世界 1.21", 2390), ("世界地图", 1200),
                                              ("时间管理方法", 890), ("项目管理", 1800), ("我的书", 900))):
            self.insert("title", title, str(i), "2026-03-10", "Editor", seconds)
        for query, terms, hours in (("creative writing time", ["creative", "writing"], 1.50),
                                    ("我的世界", ["我的世界"], 0.66), ("时间管理", ["时间管理"], 0.25),
                                    ("我的书", ["我的书"], 0.25)):
            with self.subTest(query=query):
                result = self.query(query, keyword_only=True)
                self.assertEqual((result["counted_terms"], result["title_total_hours"]), (terms, hours))
        missing = self.query("我在世界地图", keyword_only=True)
        self.assertEqual((missing["counted_terms"], missing["title_total_hours"]), (["我在世界地图"], 0))
        self.assertIn("世界地图", [m["text"] for m in missing["matches"]])
        self.assertIn("Shorten", missing["note"])

    def test_counted_titles_require_every_chinese_fragment_and_ignore_incidental_substrings(self):
        for i, (title, seconds) in enumerate((("组会 论文 初稿", 1800), ("论文组会修改", 3600),
                                              ("论文草稿", 7200), ("组会安排", 1000), ("antithesis", 900))):
            self.insert("title", title, str(i), "2026-03-10", "Editor", seconds)
        hit = self.query("论文 的 组会", keyword_only=True, limit=1)
        self.assertEqual(hit["title_total_hours"], 1.5)
        self.assertEqual(hit["counted_titles"], [{"text": "论文组会修改", "hours": 1},
                                                {"text": "组会 论文 初稿", "hours": 0.5}])
        self.assertEqual(self.query("thesis", keyword_only=True)["title_total_hours"], 0)

    def test_unspaced_chinese_question_finds_topic_and_ignores_conversational_fillers(self):
        self.insert("memory", "周三下午是组会", "wednesday")
        self.insert("memory", "我之前跟你说过周五的事吗", "different-day")
        self.insert("turn", "你之前说过的那件事，已经办好了。", "filler")
        hits = self.query("我之前跟你说过周三的事吗", keyword_only=True)
        self.assertEqual([m["ref"] for m in hits["matches"]], ["wednesday"])
        self.insert("turn", "记录选题要求", "partial")
        self.insert("turn", "论文选题进度汇总", "whole")
        hits = self.query("请帮我查一下论文选题进度", keyword_only=True)
        self.assertEqual([m["ref"] for m in hits["matches"]], ["whole", "partial"])

    def test_replaced_chunk_during_embedding_does_not_inherit_old_keyword_rank(self):
        self.insert("title", "thesis draft", "old", "2026-03-10", "Word", 3600)
        writer = connect(self.config.database_path)
        self.addCleanup(writer.close)
        def replace_while_embedding(config, texts, **kwargs):
            self.assertFalse(self.conn.in_transaction)
            if texts == ["thesis"]:
                with writer:
                    writer.execute("DELETE FROM search_chunks WHERE id=1")
                    writer.execute(
                        "INSERT INTO search_chunks(id,kind,ref,local_date,app,seconds,text,updated_at) "
                        "VALUES(1,'title','replacement','2026-03-10','Player',7200,'cats film','new')"
                    )
            return self.fake_embed(config, texts, **kwargs)

        self.embed.side_effect = replace_while_embedding
        result = self.query("thesis")
        self.assertEqual(result["mode"], "hybrid")
        self.assertEqual(result["matches"], [])
        self.assertEqual(result["title_total_hours"], 0)

    def test_ranks_and_returned_text_share_snapshot_during_concurrent_edit(self):
        self.insert("title", "thesis draft", "original", "2026-03-10", "Word", 3600)
        writer = connect(self.config.database_path)
        self.addCleanup(writer.close)
        nearest = search._nearest

        def edit_after_ranking(*args):
            ranks = nearest(*args)
            with writer:
                writer.execute("UPDATE search_chunks SET text='cats film', seconds=7200 WHERE id=1")
            return ranks

        with patch.object(search, "_nearest", side_effect=edit_after_ranking):
            result = self.query("thesis")
        self.assertEqual(result["matches"][0]["text"], "thesis draft")
        self.assertEqual(result["title_total_hours"], 1)
        self.assertEqual(self.query("thesis", keyword_only=True)["matches"], [])

    def test_vector_family_rebuilt_and_binary_representation(self):
        self.insert("turn", "thesis meeting", "t", "2026-03-10")
        self.insert("title", "cats film", "c", "2026-03-10", "Player", 60)
        first = search.build_index(self.conn, self.config, rebuild=True)
        self.assertTrue(self.refresh.call_args.kwargs["rebuild"])
        self.assertEqual((first["vectors"], first["dim"]), (2, 4))
        row = self.conn.execute("SELECT vector FROM search_vectors ORDER BY chunk_id LIMIT 1").fetchone()
        np.testing.assert_equal(np.frombuffer(row[0], dtype="<f4"), [1.0, 0.0, 0.0, 0.0])
        self.dim = 5
        changed = search.build_index(self.conn, self.config)
        self.assertEqual((changed["vectors"], changed["dim"]), (2, 5))
        self.config = replace(self.config, llm_embedding_model="replacement")
        self.query("thesis")
        families = self.conn.execute("SELECT DISTINCT model,dim FROM search_vectors").fetchall()
        self.assertEqual([tuple(r) for r in families], [("replacement", 5)])

    def test_model_unavailable_keyword_and_status(self):
        self.insert("turn", "thesis progress", "t", "2026-03-10")
        self.embed.side_effect = llm.LlmUnavailable("model not found")
        result = self.query("thesis")
        self.assertEqual(result["mode"], "keyword")
        self.assertEqual(result["matches"][0]["ref"], "t")
        self.assertIn("not installed", search.build_index(self.conn, self.config)["reason"])
        with patch.object(llm, "installed_models", return_value=()):
            status = search.index_status(self.conn, self.config)
        self.assertEqual(status["mode"], "keyword")
        self.assertIn("not installed", status["reason"])
        self.assertEqual(status["chunks"]["turn"], 1)

    def test_disabled_memory_excluded_before_and_after_embedding(self):
        self.insert("memory", "thesis private memory", "m")
        self.insert("turn", "thesis progress", "t", "2026-03-10")
        self.config = replace(self.config, memory_enabled=False)
        self.assertEqual(self.query("thesis", kinds=["memory"])["matches"], [])
        self.embed.assert_not_called()
        result = self.query("thesis")
        self.assertEqual([m["ref"] for m in result["matches"]], ["t"])
        self.assertFalse(any("private memory" in t for call in self.embed.call_args_list for t in call.args[1]))
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM search_vectors v JOIN search_chunks c ON c.id=v.chunk_id WHERE c.kind='memory'"
        ).fetchone())

    def test_validation_precedes_refresh_and_partial_title_totals_are_labeled(self):
        for query, options in [(None, {}), ("  ", {}), ("ok", {"limit": -1}), ("ok", {"kinds": ["bad"]}),
                               ("ok", {"start": "2026-02-30"}), ("ok", {"start": "2026-03-02", "end": "2026-03-01"})]:
            with self.subTest(query=query, options=options), self.assertRaises(ValueError):
                self.query(query, **options)
        self.refresh.assert_not_called()
        self.refresh.return_value["title_days_pending"] = 3
        partial = self.query("thesis", keyword_only=True)
        self.assertFalse(partial["index_complete"])
        self.assertIn("only the indexed data", partial["note"])
