import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.services import llm


class EmbeddingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = build_default_config(Path(temp.name))

    def test_batch_uses_local_model_and_preserves_input_order(self):
        with patch.object(llm, "_http_post", side_effect=[
            '{"capabilities":["embedding"]}', '{"embeddings":[[1,0.25],[0,1]]}',
        ]) as post:
            result = llm.embed(self.config, ["first", "second"], timeout=2)
        self.assertEqual(result, [[1.0, 0.25], [0.0, 1.0]])
        url, payload = post.call_args.args
        self.assertEqual(url, "http://127.0.0.1:11434/api/embed")
        self.assertEqual(payload, {"model": self.config.llm_embedding_model, "input": ["first", "second"]})
        self.assertGreater(post.call_args.kwargs["timeout"], 0)
        self.assertLessEqual(post.call_args.kwargs["timeout"], 2)

    def test_cloud_model_is_refused_before_any_text_is_sent(self):
        with patch.object(llm, "_http_post", return_value='{"remote_model":"cloud"}') as post:
            with self.assertRaises(llm.LlmUnavailable):
                llm.embed(self.config, ["private title"], model="remote-alias")
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.args[1], {"model": "remote-alias"})

    def test_invalid_vectors_are_reported_as_unavailable(self):
        for vectors in ([], [[], []], [[1], [1, 2]], ["x", "y"], [[float("nan")], [1]], [[True], [0]]):
            with self.subTest(vectors=vectors), patch.object(llm, "_http_post", side_effect=[
                "{}", json.dumps({"embeddings": vectors}),
            ]), self.assertRaises(llm.LlmUnavailable):
                llm.embed(self.config, ["a", "b"])
        with patch.object(llm, "_http_post", side_effect=AssertionError("unexpected request")):
            self.assertEqual(llm.embed(self.config, []), [])
