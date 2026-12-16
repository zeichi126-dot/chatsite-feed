"""Search results that come back without link entities are looked up by id automatically."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bin"))

NO_TOPIC = "301"   # Japanese, has t.co, no topic word, no entities
DOMAIN_ONLY = "302"  # from the domain query, no entities
WITH_SITE = "303"


def thin(pid, text):
    return {"id": pid, "text": text, "author_id": "u1", "created_at": "2026-12-16T03:00:00.000Z",
            "public_metrics": {"impression_count": 100, "like_count": 1}}


def full(pid, text, url):
    p = thin(pid, text)
    p["lang"] = "ja"
    p["entities"] = {"urls": [{"url": "https://t.co/abc", "expanded_url": url}]}
    return p


USERS = [{"id": "u1", "username": "tester", "name": "てすと"}]


class RecoverTest(unittest.TestCase):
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

    def run_script(self, argv):
        import importlib
        mod = importlib.import_module(argv[0].split(".")[0])
        buf, err = io.StringIO(), io.StringIO()
        old = sys.argv
        sys.argv = argv
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                mod.main()
        finally:
            sys.argv = old
        return buf.getvalue()

    def plan(self, new=False):
        return json.loads(self.run_script(["plan.py"] + (["--new-run"] if new else [])))

    def ingest(self, cid, payload):
        path = os.path.join(self.tmp, cid + "-%d.json" % len(os.listdir(self.tmp)))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        return json.loads(self.run_script(["ingest.py", "%s=%s" % (cid, path)]))

    def state(self):
        return json.load(open(os.path.join(self.tmp, "state", "state.json"), encoding="utf-8"))

    def seen(self):
        try:
            return json.load(open(os.path.join(self.tmp, "state", "seen.json"), encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def searches(self, plan):
        return {c["call_id"]: c for c in plan["calls"] if c["tool"] == "search_posts_all"}

    def test_missing_entities_are_looked_up_next_round(self):
        first = self.plan(new=True)
        calls = self.searches(first)
        self.assertTrue(calls)
        by_query = {}
        for cid, c in calls.items():
            by_query["domains" if "url:" in c["arguments"]["query"] else "keywords"] = cid
        paths = []
        for key, cid in by_query.items():
            if key == "keywords":
                payload = {"data": [thin(NO_TOPIC, "ここに置いとくね👇 https://t.co/abc")],
                           "includes": {"users": USERS}, "meta": {"result_count": 1}}
            else:
                payload = {"data": [thin(DOMAIN_ONLY, "話したい気分の日に使うチャット♡ https://t.co/def")],
                           "includes": {"users": USERS}, "meta": {"result_count": 1}}
            path = os.path.join(self.tmp, cid + "-search.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            paths.append("%s=%s" % (cid, path))
        nxt = json.loads(self.run_script(["ingest.py"] + paths))
        pending = self.state()["pending"]
        self.assertIn(NO_TOPIC, pending)
        self.assertIn(DOMAIN_ONLY, pending)
        self.assertTrue(pending[NO_TOPIC]["force"])
        lookups = [c for c in nxt["calls"] if c["tool"] == "get_posts_by_ids"]
        self.assertEqual(len(lookups), 1)
        self.assertEqual(sorted(lookups[0]["arguments"]["ids"]), sorted([DOMAIN_ONLY, NO_TOPIC]))
        cid = [k for k, c in {c["call_id"]: c for c in nxt["calls"]}.items() if c["tool"] == "get_posts_by_ids"][0]
        self.ingest(cid, {"data": [
            full(NO_TOPIC, "ここに置いとくね👇 https://t.co/abc", "https://chat.twimg.co.jp/"),
            full(DOMAIN_ONLY, "話したい気分の日に使うチャット♡ https://t.co/def", "https://note.com/x/n/abc"),
        ], "includes": {"users": USERS}, "meta": {"result_count": 2}})
        seen = self.seen()
        self.assertEqual(seen[NO_TOPIC], "feed")
        self.assertEqual(seen[DOMAIN_ONLY], "no-site")  # lookup confirmed: note.com is not a site
        self.assertEqual(self.state()["pending"], {})
        feed = json.load(open(os.path.join(self.tmp, "data", "chatsite-feed.json"), encoding="utf-8"))
        self.assertEqual([p["id"] for p in feed["posts"]], [NO_TOPIC])

    def test_lookup_still_without_entities_stays_queued(self):
        self.plan(new=True)
        first = self.plan()
        calls = self.searches(first)
        cid = sorted(calls)[0]
        nxt = self.ingest(cid, {"data": [thin(WITH_SITE, "ランダムチャット作った https://t.co/abc")],
                                "includes": {"users": USERS}, "meta": {"result_count": 1}})
        lookups = [c for c in nxt["calls"] if c["tool"] == "get_posts_by_ids"]
        self.assertEqual(lookups[0]["arguments"]["ids"], [WITH_SITE])
        cid = [c["call_id"] for c in nxt["calls"] if c["tool"] == "get_posts_by_ids"][0]
        self.ingest(cid, {"data": [thin(WITH_SITE, "ランダムチャット作った https://t.co/abc")],
                          "includes": {"users": USERS}, "meta": {"result_count": 1}})
        self.assertIn(WITH_SITE, self.state()["pending"])
        self.assertEqual(self.state()["pending"][WITH_SITE]["tries"], 1)

    def test_posts_with_entities_are_not_queued(self):
        self.plan(new=True)
        first = self.plan()
        cid = sorted(self.searches(first))[0]
        self.ingest(cid, {"data": [full("304", "今日のメモ https://t.co/abc", "https://example.com/x")],
                          "includes": {"users": USERS}, "meta": {"result_count": 1}})
        self.assertEqual(self.state()["pending"], {})


if __name__ == "__main__":
    unittest.main()
