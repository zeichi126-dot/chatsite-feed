"""No-JS Muse output: index.html MUSE-DATA block, muse.txt, muse.html, status.json URLs."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bin"))


class MuseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.prev = os.environ.get("CHATSITE_FEED_ROOT")
        os.environ["CHATSITE_FEED_ROOT"] = self.tmp
        os.makedirs(os.path.join(self.tmp, "state"))
        os.makedirs(os.path.join(self.tmp, "data"))
        for name in ("config.json", "index.html"):
            shutil.copy(os.path.join(ROOT, name), os.path.join(self.tmp, name))
        # start from the viewer page without any generated block
        page = open(os.path.join(self.tmp, "index.html"), encoding="utf-8").read()
        if "<!-- MUSE-DATA:START -->" in page:
            a = page.index("<!-- MUSE-DATA:START -->")
            b = page.index("<!-- MUSE-DATA:END -->") + len("<!-- MUSE-DATA:END -->\n")
            page = page[:a] + page[b:]
        open(os.path.join(self.tmp, "index.html"), "w", encoding="utf-8").write(page)
        self.original_page = page

    def tearDown(self):
        if self.prev is None:
            os.environ.pop("CHATSITE_FEED_ROOT", None)
        else:
            os.environ["CHATSITE_FEED_ROOT"] = self.prev
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, n, text_len=10):
        import feed
        import muse
        from common import load_config
        posts = {}
        for i in range(n):
            pid = str(2130000000000000000 + i)
            posts[pid] = {
                "id": pid, "url": "https://x.com/user%d/status/%s" % (i, pid), "handle": "user%d" % i,
                "name": "なまえ<&>%d" % i, "posted_at": "2026-12-16T10:00:00+09:00",
                "impressions": 100000 - i, "likes": 1, "reposts": 0, "replies": 0, "quotes": 0, "bookmarks": 0,
                "text": "ランダムチャット作った %d " % i + ("あ" * text_len) + "\n二行目 <b>",
                "sites": [{"url": "https://chat.example%d.dev" % i, "label": "ラベル", "title": "チャット"}],
                "gone": False, "qualified": True,
            }
        with contextlib.redirect_stderr(io.StringIO()):
            feed.build_feed({}, posts, {}, datetime(2026, 12, 17, tzinfo=timezone.utc), load_config())
        muse.status_update(muse.generate())

    def validate(self):
        import validate
        with contextlib.redirect_stdout(io.StringIO()):
            return validate.main(os.path.join(self.tmp, "data", "chatsite-feed.json"))

    def read(self, name):
        return open(os.path.join(self.tmp, name), encoding="utf-8").read()

    def test_outputs_generated_and_valid(self):
        self.build(12)
        self.assertEqual(self.validate(), 0)
        page = self.read("index.html")
        self.assertEqual(page.count("<!-- MUSE-DATA:START -->"), 1)
        block = page[page.index("<!-- MUSE-DATA:START -->"):page.index("<!-- MUSE-DATA:END -->")]
        self.assertEqual(block.count('<article class="muse-post"'), 12)
        self.assertIn("なまえ&lt;&amp;&gt;0", block)
        self.assertIn("二行目 &lt;b&gt;", block)
        self.assertIn('style.display="none"', block)
        # viewer markup outside the markers is untouched
        a = page.index("<!-- MUSE-DATA:START -->")
        b = page.index("<!-- MUSE-DATA:END -->") + len("<!-- MUSE-DATA:END -->\n")
        self.assertEqual(page[:a] + page[b:], self.original_page)
        self.assertIn("#12 [1サイト] @user11", self.read("muse.txt"))
        self.assertNotIn("<script", self.read("muse.html"))
        st = json.loads(self.read("status.json"))
        self.assertEqual(st["museTextUrl"], "https://zeichi126-dot.github.io/chatsite-feed/muse.txt")
        self.assertEqual(st["museHtmlUrl"], "https://zeichi126-dot.github.io/chatsite-feed/muse.html")
        # regenerating is idempotent (no duplicate blocks)
        import muse
        muse.status_update(muse.generate())
        self.assertEqual(self.read("index.html"), page)

    def test_index_block_capped_and_stale_detected(self):
        import muse
        self.build(muse.INDEX_TOP + 5)
        page = self.read("index.html")
        block = page[page.index("<!-- MUSE-DATA:START -->"):page.index("<!-- MUSE-DATA:END -->")]
        self.assertEqual(block.count('<article class="muse-post"'), muse.INDEX_TOP)
        self.assertIn("上位 %d 件" % muse.INDEX_TOP, block)
        self.assertEqual(self.read("muse.txt").count("\n#"), muse.INDEX_TOP + 5)
        self.assertEqual(self.validate(), 0)
        open(os.path.join(self.tmp, "muse.txt"), "w", encoding="utf-8").write("broken\n")
        self.assertEqual(self.validate(), 1)

    def test_muse_parts_when_text_over_300kb(self):
        self.build(700, text_len=300)
        size = os.path.getsize(os.path.join(self.tmp, "muse.txt"))
        self.assertGreater(size, 300 * 1024)
        st = json.loads(self.read("status.json"))
        self.assertEqual(len(st["museParts"]), 4)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "muse", "part-4.txt")))
        self.assertEqual(self.validate(), 0)
        self.build(5)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "muse")))
        self.assertEqual(self.validate(), 0)


if __name__ == "__main__":
    unittest.main()
