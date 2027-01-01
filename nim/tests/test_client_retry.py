"""A 503 on the first try must not cost the caller an attempt (WO-115).

Run: ./.venv/bin/python -m unittest nim.tests.test_client_retry
"""

import os
import sys
import unittest
from unittest import mock

import httpx

GARY_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if GARY_ROOT not in sys.path:
    sys.path.insert(0, GARY_ROOT)

from nim import client  # noqa: E402

PROV = {
    "name": "nvidia", "label": "NVIDIA NIM (cloud)", "base_url": "https://example.invalid/v1",
    "api_key": "k", "requires_key": True, "is_cloud": False, "extended_sampling": False,
    "default_model": "m",
}


def _factory_with(responses):
    """A client factory whose transport answers from `responses` in order."""
    calls = []

    def handler(request):
        calls.append(request)
        status, body = responses[min(len(calls) - 1, len(responses) - 1)]
        return httpx.Response(status, json=body)

    def factory(**kw):
        kw.pop("base_url", None)
        return httpx.Client(base_url="https://example.invalid/v1", transport=httpx.MockTransport(handler), **{k: v for k, v in kw.items() if k != "base_url"})

    return factory, calls


class Retry(unittest.TestCase):
    def setUp(self):
        self.p1 = mock.patch.object(client.providers, "resolve", return_value=PROV)
        self.p2 = mock.patch.object(client.models, "resolve_model_id", return_value="m")
        self.p3 = mock.patch.object(client, "_RETRY_BACKOFF_S", (0.0, 0.0, 0.0))
        self.p4 = mock.patch.object(client.time, "sleep", lambda s: None)
        for p in (self.p1, self.p2, self.p3, self.p4):
            p.start()

    def tearDown(self):
        for p in (self.p1, self.p2, self.p3, self.p4):
            p.stop()

    def test_two_503s_then_200_costs_one_attempt(self):
        ok = {"choices": [{"message": {"content": "from build123d import *"}}]}
        factory, calls = _factory_with([(503, {"error": "Service temporarily overloaded"}), (503, {"error": "x"}), (200, ok)])
        with mock.patch.object(client, "_client_factory", factory):
            out = client.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(out, "from build123d import *")
        self.assertEqual(len(calls), 3)

    def test_four_503s_raise_after_the_last_retry(self):
        factory, calls = _factory_with([(503, {"error": "overloaded"})])
        with mock.patch.object(client, "_client_factory", factory):
            with self.assertRaises(client.ProviderError) as cm:
                client.chat([{"role": "user", "content": "hi"}])
        self.assertIn("HTTP 503", str(cm.exception))
        self.assertEqual(len(calls), 4)  # 1 + 3 retries

    def test_410_is_not_retried(self):
        factory, calls = _factory_with([(410, {"detail": "end of life"})])
        with mock.patch.object(client, "_client_factory", factory):
            with self.assertRaises(client.ProviderError) as cm:
                client.chat([{"role": "user", "content": "hi"}])
        self.assertIn("HTTP 410", str(cm.exception))
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
