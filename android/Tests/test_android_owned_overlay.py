"""Exercise the generic HTTP overlay route, not a particular engine protocol."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app/src/main/python'))
import android_engine_view


class OverlayRoutes(AsyncHTTPTestCase):
    def get_app(self):
        self.owner = object()
        self.imports = object()
        app = Application()
        android_engine_view.routes(app, lambda: self.owner, self.imports)
        return app

    def test_reads_current_owner_without_private_engine_capture(self):
        with patch.object(android_engine_view, 'snapshot', return_value={'available': True}) as snapshot:
            response = self.fetch('/android/engine-view/state?visible=')
        self.assertEqual(response.code, 200)
        self.assertEqual(response.body, b'{"available": true}')
        self.assertIs(snapshot.call_args.args[0], self.owner)
        self.assertIs(snapshot.call_args.args[1], self.imports)


if __name__ == '__main__':
    unittest.main()
