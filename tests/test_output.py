"""Feed layout for automated readers: one post per line, flat fields, status.json, split parts."""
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


def _rec(i, text_len=20):
    pid = str(2130000000000000000 + i)
    return {
        "id": pid, "url": "https://x.com/user%d/status/%s" % (i, pid), "handle": "user%d" % i,
        "name": "なまえ%d" % i, "avatar": "https://pbs.twimg.com/profile_images/x.jpg",
        "posted_at": "2026-12-16T10:00:00+09:00", "lang": "ja",
        "impressions": 100000 - i, "likes": 1, "reposts": 0, "replies": 0, "quotes": 0, "bookmarks": 0,
        "counted_at": "2026-12-17T04:00:00+09:00",
        "text": "ランダムチャット作った " + ("あ" * text_len) + "\nhttps://chat.example%d.dev/" % i,
        "sites": [{"url": "https://chat.example%d.dev" % i, "domain": "chat.example%d.dev" % i,
                   "label": None, "title": "チャット", "description": "説明" * 20}]
                 + ([{"url": "https://b.example%d.dev" % i, "domain": "b.example%d.dev" % i,
                      "label": "B", "title": None, "description": None}] if i % 3 == 0 else []),
        "gone": False, "qualified": True,
    }


class OutputTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.prev = os.environ.get("CHATSITE_FEED_ROOT")
        os.environ["CHATSITE_FEED_ROOT"] = self.tmp
        os.makedirs(os.path.join(self.tmp, "state"))
        os.makedirs(os.path.join(self.tmp, "data"))
        shutil.copy(os.path.join(ROOT, "config.json"), os.path.join(self.tmp, "config.json"))
        shutil.copy(os.path.join(ROOT, "index.html"), os.path.join(self.tmp, "index.html"))

    def tearDown(self):
        if self.prev is None:
            os.environ.pop("CHATSITE_FEED_ROOT", None)
        else:
            os.environ["CHATSITE_FEED_ROOT"] = self.prev
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, n, text_len=20):
        import feed
        from common import load_config
        posts = {r["id"]: r for r in (_rec(i, text_len) for i in range(n))}
        with contextlib.redirect_stderr(io.StringIO()):
            feed.build_feed({}, posts, {}, datetime(2026, 12, 17, tzinfo=timezone.utc), load_config())
        return json.load(open(os.path.join(self.tmp, "data", "chatsite-feed.json"), encoding="utf-8"))

    def validate(self):
        import validate
        with contextlib.redirect_stdout(io.StringIO()):
            return validate.main(os.path.join(self.tmp, "data", "chatsite-feed.json"))

    def test_flat_one_post_per_line_and_status(self):
        feed_obj = self.build(30)
        self.assertEqual(self.validate(), 0)
        for p in feed_obj["posts"]:
            self.assertEqual(set(p), {"id", "url", "handle", "name", "posted_at", "kind", "impressions",
                                      "likes", "reposts", "replies", "quotes", "bookmarks", "text", "sites", "gone"})
            for s in p["sites"]:
                self.assertEqual(set(s), {"url", "label", "title"})
        lines = open(os.path.join(self.tmp, "data", "chatsite-feed.json"), encoding="utf-8").read().splitlines()
        self.assertEqual(len(lines), 30 + 4)
        st = json.load(open(os.path.join(self.tmp, "status.json"), encoding="utf-8"))
        self.assertEqual(st["count"], 30)
        self.assertEqual(st["singleCount"] + st["multiCount"], 30)
        self.assertEqual(st["multiCount"], 10)
        self.assertEqual(st["dataUrl"], "https://zeichi126-dot.github.io/chatsite-feed/data/chatsite-feed.json")
        self.assertEqual(st["rawDataUrl"], "https://raw.githubusercontent.com/zeichi126-dot/chatsite-feed/main/data/chatsite-feed.json")
        self.assertEqual(st["parts"], [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "data", "parts")))

    def test_split_parts_when_over_300kb(self):
        feed_obj = self.build(400, text_len=400)
        size = os.path.getsize(os.path.join(self.tmp, "data", "chatsite-feed.json"))
        self.assertGreater(size, 300 * 1024)
        st = json.load(open(os.path.join(self.tmp, "status.json"), encoding="utf-8"))
        self.assertEqual(len(st["parts"]), 3)
        joined = []
        for n in range(1, 4):
            part = json.load(open(os.path.join(self.tmp, "data", "parts", "part-%d.json" % n), encoding="utf-8"))
            self.assertEqual(part["part"], n)
            joined += part["posts"]
        self.assertEqual(joined, feed_obj["posts"])
        self.assertEqual(self.validate(), 0)
        os.remove(os.path.join(self.tmp, "data", "parts", "part-2.json"))
        self.assertEqual(self.validate(), 1)
        # shrinking back under the limit removes the parts again
        self.build(10)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "data", "parts")))
        self.assertEqual(self.validate(), 0)

    def test_two_posts_on_one_line_is_rejected(self):
        self.build(5)
        path = os.path.join(self.tmp, "data", "chatsite-feed.json")
        lines = open(path, encoding="utf-8").read().splitlines()
        lines[3:5] = [lines[3] + lines[4]]
        open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
        self.assertEqual(self.validate(), 1)


if __name__ == "__main__":
    unittest.main()
