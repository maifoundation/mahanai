from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

import httpx

from mahanai import config, quickstart


class QuickstartTests(unittest.TestCase):
    def test_pick_default_prefers_coder_models_and_skips_embeddings(self) -> None:
        self.assertEqual("qwen2.5-coder:7b", quickstart.pick_default_model(["nomic-embed-text", "llama2", "qwen2.5-coder:7b"]))
        self.assertEqual("llama2", quickstart.pick_default_model(["nomic-embed-text", "llama2"]))
        self.assertIsNone(quickstart.pick_default_model(["nomic-embed-text"]))
        self.assertIsNone(quickstart.pick_default_model([]))

    def test_openai_endpoint_and_host_env(self) -> None:
        self.assertEqual("http://localhost:11434/v1", quickstart.openai_base_url("http://localhost:11434/"))
        with patch.dict(os.environ, {"OLLAMA_HOST": "10.0.0.5:11434"}):
            self.assertEqual("http://10.0.0.5:11434", quickstart.ollama_host())

    def test_detect_unreachable_is_not_ready(self) -> None:
        with patch.object(quickstart.httpx, "get", side_effect=httpx.ConnectError("refused")):
            st = quickstart.detect_ollama("http://localhost:1")
        self.assertFalse(st.reachable)
        self.assertFalse(st.ready)

    def test_detect_lists_models(self) -> None:
        class R:
            def raise_for_status(self): pass
            def json(self): return {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "llama3.1:8b"}]}
        with patch.object(quickstart.httpx, "get", return_value=R()):
            st = quickstart.detect_ollama()
        self.assertTrue(st.ready)
        self.assertEqual(["qwen2.5-coder:7b", "llama3.1:8b"], st.models)

    def test_configure_saves_providers_and_default_without_any_key(self) -> None:
        st = quickstart.OllamaStatus(True, "http://localhost:11434", ["llama3.1:8b", "qwen2.5-coder:7b"])
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"MAHANAI_CONFIG_DIR": td}):
            chosen = quickstart.configure_ollama(st)
            providers = config.load_ollama_providers()
            self.assertEqual("qwen2.5-coder:7b", chosen)
            self.assertEqual(chosen, config.load_default_model())
            self.assertEqual({"qwen2.5-coder:7b", "llama3.1:8b"}, set(providers))
            self.assertEqual("http://localhost:11434/v1", providers[chosen]["url"])
            self.assertEqual("ollama", providers[chosen]["api_key"])  # placeholder, not a secret


if __name__ == "__main__":
    unittest.main()
