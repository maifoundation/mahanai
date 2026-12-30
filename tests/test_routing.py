from __future__ import annotations

import unittest

from mahanai import routing


class ClassifyTests(unittest.TestCase):
    def test_read_only_steps_are_light(self) -> None:
        for text in (
            "search the repo for TODO comments",
            "summarize README.md",
            "where is the config loaded?",
            "write a docstring boilerplate for this module",
            "explain what this function does",
        ):
            self.assertEqual(routing.LIGHT, routing.classify_step(text), text)

    def test_edits_and_refactors_are_heavy(self) -> None:
        for text in (
            "refactor the auth module to use dataclasses",
            "fix the failing test in test_cart.py",
            "implement retry logic",
            "summarize the file and then rewrite it",  # heavy verb wins
        ):
            self.assertEqual(routing.HEAVY, routing.classify_step(text), text)

    def test_ambiguous_empty_and_long_default_to_primary(self) -> None:
        self.assertEqual(routing.HEAVY, routing.classify_step("hello there"))
        self.assertEqual(routing.HEAVY, routing.classify_step(""))
        self.assertEqual(routing.HEAVY, routing.classify_step("search " + "x" * 700))
        self.assertEqual(routing.HEAVY, routing.classify_step("explain ```a``` and ```b```"))


class CheapModelTests(unittest.TestCase):
    MODELS = [
        {"label": "Claude Sonnet", "name": "claude-sonnet-4-6", "mode": "claude"},
        {"label": "qwen", "name": "qwen2.5-coder:7b", "mode": "ollama", "ollama_url": "http://localhost:11434/v1"},
    ]

    def test_defaults_to_first_ollama_model(self) -> None:
        self.assertEqual("qwen2.5-coder:7b", routing.find_cheap_model(self.MODELS)["name"])

    def test_configured_name_or_label_wins_and_unknown_is_none(self) -> None:
        self.assertEqual("claude-sonnet-4-6", routing.find_cheap_model(self.MODELS, "Claude Sonnet")["name"])
        self.assertIsNone(routing.find_cheap_model(self.MODELS, "nope"))
        self.assertIsNone(routing.find_cheap_model([self.MODELS[0]]))


class StatsTests(unittest.TestCase):
    PRICING = {"claude-sonnet-4-6": (3.0, 15.0), "claude-haiku-4-5-20251001": (0.8, 4.0)}

    def test_savings_vs_primary(self) -> None:
        stats = routing.RouteStats()
        stats.record_primary()
        saved = stats.record_routed(1_000_000, 1_000_000, (3.0, 15.0), (0.0, 0.0))
        self.assertAlmostEqual(18.0, saved)
        self.assertEqual(2, stats.total_calls)
        self.assertEqual(1, stats.routed_calls)
        self.assertAlmostEqual(18.0, stats.saved_usd)
        self.assertIn("1 of 2 calls (50%)", stats.summary_lines()[0])

    def test_cheap_paid_model_only_counts_difference(self) -> None:
        stats = routing.RouteStats()
        stats.record_routed(1_000_000, 0, (3.0, 15.0), (0.8, 4.0))
        self.assertAlmostEqual(2.2, stats.saved_usd)

    def test_unpriced_primary_counts_zero_savings_and_says_so(self) -> None:
        stats = routing.RouteStats()
        stats.record_routed(10, 10, None, (0.0, 0.0))
        self.assertEqual(0.0, stats.saved_usd)
        self.assertTrue(any("no pricing data" in line for line in stats.summary_lines()))

    def test_local_ollama_is_free_but_remote_is_unpriced(self) -> None:
        local = {"mode": "ollama", "name": "x", "ollama_url": "http://localhost:11434/v1"}
        remote = {"mode": "ollama", "name": "x", "ollama_url": "http://gpu.example.com/v1"}
        self.assertEqual((0.0, 0.0), routing.pricing_for(local, self.PRICING))
        self.assertIsNone(routing.pricing_for(remote, self.PRICING))
        self.assertEqual((3.0, 15.0), routing.pricing_for({"name": "claude-sonnet-4-6"}, self.PRICING))


if __name__ == "__main__":
    unittest.main()
