import unittest
from unittest.mock import MagicMock, patch
from Core.providers.gateway import ModelProviderGateway
from Core.providers.tracker import QuotaTracker
from Core.providers.base import BaseProvider, ProviderResponse

class DummyProvider(BaseProvider):
    def __init__(self, name: str, should_fail: bool = False, fail_status: int = 429):
        super().__init__(name=name)
        self.should_fail = should_fail
        self.fail_status = fail_status
        self.call_count = 0

    def complete(self, messages, temperature=0.2, tools=None, model=None, **kwargs):
        self.call_count += 1
        if self.should_fail:
            raise RuntimeError(f"HTTP {self.fail_status}: Quota exceeded or error")
        return ProviderResponse(
            content=f"Response from {self.name}",
            model=model or f"model-{self.name}",
            provider=self.name,
            usage={"total_tokens": 42}
        )

class ProviderGatewayTests(unittest.TestCase):
    def setUp(self):
        self.tracker = QuotaTracker()
        self.gateway = ModelProviderGateway(quota_tracker=self.tracker)

    def test_single_provider_success(self):
        p1 = DummyProvider("nim")
        self.gateway.register_provider("complex", p1)
        resp = self.gateway.complete("complex", [{"role": "user", "content": "hello"}])
        self.assertEqual(resp.content, "Response from nim")
        self.assertEqual(p1.call_count, 1)

    def test_failover_rotates_to_next_provider_on_429(self):
        p1 = DummyProvider("gemini_direct", should_fail=True, fail_status=429)
        p2 = DummyProvider("groq", should_fail=False)
        self.gateway.register_provider("complex", p1)
        self.gateway.register_provider("complex", p2)

        resp = self.gateway.complete("complex", [{"role": "user", "content": "analyze project"}])
        self.assertEqual(resp.content, "Response from groq")
        self.assertEqual(p1.call_count, 1)
        self.assertEqual(p2.call_count, 1)
        self.assertTrue(self.tracker.is_cooling_down("gemini_direct"))

    def test_cool_down_skips_cooling_provider(self):
        p1 = DummyProvider("gemini_direct", should_fail=True, fail_status=429)
        p2 = DummyProvider("groq", should_fail=False)
        self.gateway.register_provider("complex", p1)
        self.gateway.register_provider("complex", p2)

        # First call triggers 429 and cools down p1
        self.gateway.complete("complex", [{"role": "user", "content": "call 1"}])
        self.assertEqual(p1.call_count, 1)

        # Second call should skip p1 immediately because it is in cooldown
        resp2 = self.gateway.complete("complex", [{"role": "user", "content": "call 2"}])
        self.assertEqual(resp2.content, "Response from groq")
        self.assertEqual(p1.call_count, 1) # p1 not called again
        self.assertEqual(p2.call_count, 2)

    def test_preserves_messages_across_failover(self):
        p1 = DummyProvider("p1", should_fail=True, fail_status=402)
        p2 = DummyProvider("p2", should_fail=False)
        self.gateway.register_provider("complex", p1)
        self.gateway.register_provider("complex", p2)

        input_msgs = [
            {"role": "system", "content": "sys prompt"},
            {"role": "user", "content": "user query"}
        ]
        resp = self.gateway.complete("complex", input_msgs)
        self.assertEqual(resp.provider, "p2")

if __name__ == "__main__":
    unittest.main()
