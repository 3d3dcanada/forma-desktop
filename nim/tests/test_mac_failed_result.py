import tempfile
import unittest
from pathlib import Path
from unittest import mock
from nim import mac


class FailedMacResult(unittest.TestCase):
    def test_failed_driver_cannot_publish_its_last_step(self):
        with tempfile.TemporaryDirectory() as root:
            step = Path(root) / "old.step"
            step.write_text("stale artifact from failed MAC run")
            for status, error in ((1, None), (0, "fatal")):
                result = {"returncode": status, "error_type": error, "step": str(step), "log": "injected failure"}
                with self.subTest(status=status, error=error), \
                     mock.patch.object(mac, "available", return_value=(True, "ready")), \
                     mock.patch.object(mac, "_run_driver", return_value=result), \
                     mock.patch("nim.generate._run_inspect", return_value=({}, None)), \
                     mock.patch("nim.measure.measure_step", return_value={"size": [1, 1, 1], "volume": 1}), \
                     mock.patch("nim.corpus.record"):
                    reply = mac.generate_via_mac("part", root, "x.py", root)
                self.assertFalse(reply["ok"], reply)


if __name__ == "__main__":
    unittest.main()
