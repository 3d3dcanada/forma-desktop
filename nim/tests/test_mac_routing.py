"""Exercise MAC's installed client factory without sending a network request."""

import os
import subprocess
import unittest
from nim import mac


class MacRouting(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(mac.MAC_PYTHON), "MAC venv not installed")
    def test_installed_factory_and_drift_guards(self):
        code = '''
from unittest import mock
from nim.mac_driver import _configure_nodes
from multi_agent_cad import config, nodes
url = "http://127.0.0.1:9/v1"
with mock.patch("socket.socket.connect", side_effect=AssertionError("network forbidden")):
    _configure_nodes(nodes, config, url)
    with nodes._llm_client() as client:
        assert str(client.base_url).rstrip("/") == url
    del nodes._DS_BASE_URL
    try:
        _configure_nodes(nodes, config, url)
    except RuntimeError as e:
        assert "missing" in str(e)
    else:
        raise AssertionError("missing routing global was silently recreated")
    nodes._DS_BASE_URL = url
    client = mock.MagicMock()
    client.__enter__.return_value.base_url = "https://wrong.invalid/v1"
    with mock.patch.object(nodes, "_llm_client", return_value=client):
        try:
            _configure_nodes(nodes, config, url)
        except RuntimeError as e:
            assert "endpoint disagrees" in str(e)
        else:
            raise AssertionError("misrouted client accepted")
print("installed MAC client route verified; missing-global and wrong-endpoint probes rejected; no network")
'''
        result = subprocess.run([mac.MAC_PYTHON, "-c", code], capture_output=True, text=True,
                                timeout=45, cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                                env={**os.environ, "DASHSCOPE_API_KEY": "offline-test-key"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("no network", result.stdout)


if __name__ == "__main__":
    unittest.main()
