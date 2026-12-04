"""PGN text from headers, comments and the games DB must not become browser HTML."""

from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node.js is required for browser JavaScript tests")
class TestWebHtmlEscape(unittest.TestCase):
    def test_pgn_header_and_comment_are_escaped(self):
        app = (Path(__file__).parents[1] / "web/picoweb/static/js/app.js").read_text()
        functions = []
        for name in ("escapeHtml", "getWebGameHeader", "WebExporter"):
            start = app.index("function " + name + "(")
            end = app.index("\n}", start) + 2
            functions.append(app[start:end])
        program = "\n".join(functions) + r"""
var assert = require('assert');
var evil = '<img src=x onerror=alert(1)>';
var header = getWebGameHeader({White: evil, WhiteElo: '1', Black: 'Player <AI>', BlackElo: '2',
                               Event: '"e"', Site: "s'", Date: 'a&b'});
assert(!header.includes('<img'), header);
assert(header.includes('&lt;img src=x onerror=alert(1)&gt;'), header);
assert(header.includes('Player &lt;AI&gt;'), header);
assert(header.includes('&quot;e&quot;, s&#39; a&amp;b'), header);
var exporter = new WebExporter();
exporter.put_comment(evil);
assert(!exporter.toString().includes('<img'), exporter.toString());
assert(exporter.toString().includes('&lt;img'), exporter.toString());
"""
        result = subprocess.run(["node", "-e", program], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
