import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import prices
from pipeline.configuration.provider_literals import MISTRAL_FLASH, MISTRAL_LARGE, MISTRAL_NANO


def _field(model, field):
    row = prices.lookup(model)
    assert row is not None, model
    return row[field]


class PricesTest(unittest.TestCase):
    def test_lookup_order(self):
        self.assertEqual(_field("claude-opus-5-5", "input"), 4.0)
        self.assertEqual(_field("claude-opus-4-8", "input"), 5.0)
        self.assertEqual(_field("claude-sonnet-5-5", "output"), 10.0)
        self.assertEqual(_field("claude-sonnet-4-6", "input"), 3.0)
        self.assertEqual(_field("claude-haiku-5-5", "input"), 0.10)
        self.assertEqual(_field("claude-haiku-4-5", "input"), 1.0)

    def test_one_session_per_5_6_model(self):
        tokens = {"input_tokens": 1_000_000, "output": 1_000_000, "cache_read": 1_000_000, "cache_write": 1_000_000}
        for model, usd in (("claude-opus-5-6", 4 + 20 + 0.2 + 5), ("claude-sonnet-5-6", 2 + 10 + 0.1 + 2.5), ("claude-sonnet-5-5", 2 + 10 + 0.1 + 2.5)):
            with self.subTest(model=model):
                self.assertAlmostEqual(prices.cost(model, **tokens) or 0, usd)

    def test_second_provider_models(self):
        for model, usd in ((MISTRAL_LARGE, 0.70 + 0.07 + 2.10), (MISTRAL_FLASH, 0.21 + 0.025 + 0.60), (MISTRAL_NANO, 0.105 + 0.0125 + 0.30)):
            with self.subTest(model=model):
                usage = {"input_tokens": 2_000_000, "cached_input_tokens": 1_000_000, "output_tokens": 1_000_000}
                self.assertAlmostEqual(prices.vibe_cost(model, usage), usd)

    def test_unknown(self):
        self.assertIsNone(prices.lookup("gpt-x"))
        self.assertIsNone(prices.lookup(None))
        self.assertIsNone(prices.cost("gpt-x", 5))

    def test_cost(self):
        c = prices.cost("claude-opus-5-5", input_tokens=1_000_000, output=1_000_000, cache_read=1_000_000, cache_write=1_000_000)
        assert c is not None
        self.assertAlmostEqual(c, 4 + 20 + 0.2 + 5)


if __name__ == "__main__":
    unittest.main()
