"""plan.py emits a first backfill plan; ingest.py merges a sample result file."""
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

SINGLE = "2130924287506997420"
MULTI = "2132850780000686089"
MINOR = "2130000000000000001"
FOREIGN = "2130000000000000002"
RETWEET = "2130000000000000003"
OFF = "2130000000000000004"


def _post(pid, text, handle, name, impressions, urls, **extra):
    entities = []
    body = text
    for i, u in enumerate(urls):
        short = "https://t.co/s%s%d" % (pid[-3:], i)
        body = body.replace("{%d}" % i, short)
        entities.append({
            "url": short,
            "expanded_url": u["url"],
            "title": u.get("title"),
            "description": u.get("description"),
        })
    post = {
        "id": pid,
        "text": body,
        "author_id": handle,
        "created_at": extra.pop("created_at", "2026-12-16T03:00:00.000Z"),
        "lang": extra.pop("lang", "ja"),
        "public_metrics": {
            "impression_count": impressions,
            "like_count": extra.pop("likes", 10),
            "retweet_count": 2,
            "reply_count": 1,
            "quote_count": 0,
            "bookmark_count": 4,
        },
        "entities": {"urls": entities},
    }
    post.update(extra)
    return post


def sample_payload():
    single = _post(
        SINGLE,
        "日本人しかマッチングできない可愛いランダムチャット作ってみたのでぜひ...! {0}",
        "am4", "AM4", 15500000,
        [{"url": "https://chat.am4.app/", "title": "AM4 chat", "description": "かわいいランダムチャット"}],
    )
    multi = _post(
        MULTI,
        "\n".join([
            "自分用のランダムチャットメモ",
            "【だれかとチャット】 {0}",
            "【ヤリもく専用】 {1}",
            "【ランダムで見せ合い】 {2}",
            "【MBTIマッチ】 {3}",
            "【猫のやつ】 {4}",
        ]),
        "memo", "めも", 361000,
        [
            {"url": "https://darekato.pengu.info/"},
            {"url": "https://8585.yarimoku.app/s/qwwwkfqo"},
            {"url": "https://twing.wiki/misekkooo"},
            {"url": "https://enaso.neocities.org/mbti_match", "title": "MBTIマッチ"},
            {"url": "https://twostrangers.social"},
        ],
        likes=80,
    )
    minor = _post(MINOR, "高校生向けのランダムチャット {0}", "bad", "bad", 100,
                  [{"url": "https://example.com/chat"}])
    foreign = _post(FOREIGN, "cute random chat {0}", "en", "EN", 100,
                    [{"url": "https://chat.am4.app/en"}], lang="en")
    rt = _post(RETWEET, "RT @someone: ランダムチャット {0}", "rt", "rt", 100,
               [{"url": "https://chat.am4.app/rt"}])
    off = _post(OFF, "今日の天気です {0}", "weather", "天気", 100,
                [{"url": "https://example.com/weather"}])
    return {
        "data": [single, multi, minor, foreign, rt, off],
        "includes": {"users": [
            {"id": "am4", "name": "AM4", "username": "Am4app",
             "profile_image_url": "https://pbs.twimg.com/profile_images/am4.jpg"},
            {"id": "memo", "name": "めも", "username": "DMyrtis49317",
             "profile_image_url": "https://pbs.twimg.com/profile_images/memo.jpg"},
            {"id": "bad", "name": "bad", "username": "baduser"},
            {"id": "en", "name": "EN", "username": "enuser"},
            {"id": "rt", "name": "rt", "username": "rtuser"},
            {"id": "weather", "name": "天気", "username": "weather"},
        ]},
    }


class IngestPlanTest(unittest.TestCase):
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

    def test_first_seed_plan_is_lookup_batches(self):
        shutil.copy(os.path.join(ROOT, "state", "seed-ids.json"), os.path.join(self.tmp, "state", "backfill.json"))
        import plan
        buf = io.StringIO()
        sys.argv = ["plan.py", "--new-run"]
        with contextlib.redirect_stdout(buf):
            plan.main()
        out = json.loads(buf.getvalue())
        self.assertFalse(out["done"])
        self.assertGreaterEqual(out["backfill"], 145)
        self.assertEqual(len(out["calls"]), 4)
        ids = []
        for call in out["calls"]:
            self.assertEqual(call["tool"], "get_posts_by_ids")
            self.assertEqual(len(call["arguments"]["ids"]), 25)
            self.assertNotIn("query", call["arguments"])
            ids.extend(call["arguments"]["ids"])
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids[0], max(ids, key=lambda s: int(s)))

    def test_sample_result_merges_single_and_multi(self):
        ids = [SINGLE, MULTI, MINOR, FOREIGN, RETWEET, OFF]
        with open(os.path.join(self.tmp, "state", "backfill.json"), "w", encoding="utf-8") as f:
            json.dump(ids, f)
        import plan
        import ingest
        import validate
        buf = io.StringIO()
        sys.argv = ["plan.py", "--new-run"]
        with contextlib.redirect_stdout(buf):
            plan.main()
        planned = json.loads(buf.getvalue())
        self.assertEqual(planned["calls"][0]["tool"], "get_posts_by_ids")
        sample = os.path.join(self.tmp, "sample.txt")
        with open(sample, "w", encoding="utf-8") as f:
            f.write("get_posts_by_ids\n\n")
            json.dump(sample_payload(), f, ensure_ascii=False)
            f.write("\n\nX reads left for this user: 28 of 30 this minute, 640 of 1000 today\n")
        buf = io.StringIO()
        err = io.StringIO()
        sys.argv = ["ingest.py", "C1=%s" % sample]
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            ingest.main()
        self.assertIn("calls this run: 1", err.getvalue())
        nxt = json.loads(buf.getvalue())
        self.assertTrue(any(c["tool"] == "search_posts_all" for c in nxt["calls"]))
        feed = json.load(open(os.path.join(self.tmp, "data", "chatsite-feed.json"), encoding="utf-8"))
        self.assertEqual(feed["count"], 2)
        self.assertEqual([p["id"] for p in feed["posts"]], [SINGLE, MULTI])
        single, multi = feed["posts"]
        self.assertEqual(single["kind"], "single")
        self.assertEqual(single["handle"], "Am4app")
        self.assertEqual(single["impressions"], 15500000)
        self.assertNotIn("avatar", single)
        self.assertEqual(single["sites"][0]["url"], "https://chat.am4.app")
        self.assertEqual(single["sites"][0]["title"], "AM4 chat")
        self.assertEqual(set(single["sites"][0]), {"url", "label", "title"})
        self.assertIn("ランダムチャット", single["text"])
        self.assertEqual(multi["kind"], "multi")
        self.assertEqual(len(multi["sites"]), 5)
        self.assertEqual(multi["sites"][0]["label"], "だれかとチャット")
        self.assertEqual(multi["sites"][3]["label"], "MBTIマッチ")
        self.assertEqual(multi["sites"][3]["title"], "MBTIマッチ")
        blob = json.dumps(feed, ensure_ascii=False)
        self.assertNotIn("高校生", blob)
        self.assertNotIn("今日の天気", blob)
        self.assertNotIn(MINOR, blob)
        posts = json.load(open(os.path.join(self.tmp, "state", "posts.json"), encoding="utf-8"))
        self.assertEqual(set(posts), {SINGLE, MULTI})
        state = json.load(open(os.path.join(self.tmp, "state", "state.json"), encoding="utf-8"))
        self.assertEqual(state["budget"]["reads_left_today"], 640)
        self.assertEqual(state["budget"]["used"], 1)
        self.assertGreater(state["excluded_counts"]["minor"], 0)
        self.assertEqual(validate.main(os.path.join(self.tmp, "data", "chatsite-feed.json")), 0)
        backfill = json.load(open(os.path.join(self.tmp, "state", "backfill.json"), encoding="utf-8"))
        self.assertEqual(backfill, [])


if __name__ == "__main__":
    unittest.main()
