import threading
import unittest
from unittest.mock import MagicMock

from eboard.certabo.led_control import CertaboLedControl


class TestCertaboLedControl(unittest.TestCase):

    def test_led_thread_does_not_block_interpreter_exit(self):
        led_control = CertaboLedControl(MagicMock())
        self.addCleanup(led_control.stop)
        led_threads = [t for t in threading.enumerate() if getattr(t, "_target", None) == led_control._main_loop]
        self.assertEqual(len(led_threads), 1)
        self.assertTrue(led_threads[0].daemon)


if __name__ == "__main__":
    unittest.main()
