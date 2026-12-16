"""Call planning stays inside the read budget and prefers the backfill queue."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin"))
from common import default_state, jst_iso, load_config  # noqa: E402
from plan import due_for_refresh, make_plan, start_run  # noqa: E402

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cfg():
    return load_config()


def armed(backfill=None, reads=None, used=0, minute=None):
    c = cfg()
    st = default_state(c)
    st["budget"]["utc_day"] = NOW.strftime("%Y-%m-%d")
    st["budget"]["used"] = used
    st["budget"]["reads_left_today"] = reads
    if minute is not None:
        st["budget"]["reads_left_minute"] = minute
        st["budget"]["observed_at"] = jst_iso(NOW)
    st["backfill"] = list(backfill or [])
    start_run(st, NOW, c)
    return st, c


class PlanBudgetTest(unittest.TestCase):
    def test_backfill_is_batches_of_25_and_blocks_search(self):
        ids = [str(3000 + i) for i in range(60)]
        st, c = armed(ids)
        calls, info = make_plan(st, {}, {}, NOW, c)
        self.assertFalse(info["done"])
        self.assertLessEqual(len(calls), 4)
        self.assertTrue(all(call["tool"] == "get_posts_by_ids" for call in calls))
        # 60 ids fill 25+25+10. The spare slot is not spent on a search.
        self.assertEqual([len(call["arguments"]["ids"]) for call in calls], [25, 25, 10])
        self.assertNotIn("search_posts_all", [call["tool"] for call in calls])
        flat = [i for call in calls for i in call["arguments"]["ids"]]
        self.assertEqual(flat[0], "3059")
        self.assertTrue(all(isinstance(i, str) for i in flat))
        fields = calls[0]["arguments"]["post.fields"]
        self.assertIn("entities", fields)
        self.assertIn("public_metrics", fields)
        self.assertIn("note_post", fields)
        self.assertIn("author_id", calls[0]["arguments"]["expansions"])
        self.assertLessEqual(len(calls[0]["arguments"]["ids"]), 25)

    def test_queries_are_broad_and_short(self):
        c = cfg()
        self.assertGreaterEqual(len(c["search_queries"]), 2)
        for q in c["search_queries"]:
            self.assertLessEqual(len(q["query"]), 512)
            self.assertIn(" OR ", q["query"])
            self.assertIn("has:links", q["query"])
            self.assertIn("-is:retweet", q["query"])
        self.assertIn("ランダムチャット", c["search_queries"][0]["query"])
        self.assertIn("url:", c["search_queries"][1]["query"])

    def test_no_call_when_reads_left_below_reserve(self):
        st, c = armed(["100"], reads=299)
        calls, info = make_plan(st, {}, {}, NOW, c)
        self.assertEqual(calls, [])
        self.assertTrue(info["done"])
        self.assertEqual(info["reason"], "account-reserve")

    def test_call_when_reads_left_is_exactly_reserve(self):
        st, c = armed(["100"], reads=300)
        calls, info = make_plan(st, {}, {}, NOW, c)
        self.assertEqual(len(calls), 1)
        self.assertFalse(info["done"])

    def test_daily_cap(self):
        st, c = armed(["100"], reads=900, used=80)
        calls, info = make_plan(st, {}, {}, NOW, c)
        self.assertEqual(calls, [])
        self.assertEqual(info["reason"], "budget")
        self.assertTrue(info["done"])

    def test_minute_budget_waits(self):
        st, c = armed(["100"], reads=900, minute=0)
        calls, info = make_plan(st, {}, {}, NOW, c)
        self.assertEqual(calls, [])
        self.assertEqual(info["wait_seconds"], 60)
        self.assertFalse(info["done"])

    def test_forward_search_uses_watermark_not_a_reread(self):
        st, c = armed([])
        st["queries"]["keywords"]["high_water"] = "2130000000000000000"
        calls, info = make_plan(st, {}, {}, NOW, c)
        searches = [call for call in calls if call["tool"] == "search_posts_all"]
        self.assertGreaterEqual(len(searches), 1)
        first = next(call for call in searches if call.get("query_key") == "keywords")
        self.assertEqual(first["arguments"]["max_results"], 25)
        self.assertEqual(first["arguments"]["sort_order"], "recency")
        self.assertEqual(first["arguments"]["since_id"], "2130000000000000000")
        self.assertNotIn("start_time", first["arguments"])
        self.assertNotIn("next_token", first["arguments"])
        self.assertFalse(info["done"])

    def test_bootstrap_uses_start_time_only_without_a_watermark(self):
        st, c = armed([])
        calls, _info = make_plan(st, {}, {}, NOW, c)
        forwards = [call for call in calls if call["kind"] == "search" and call["page"] == "forward"]
        self.assertGreaterEqual(len(forwards), 1)
        for call in forwards:
            self.assertIn("start_time", call["arguments"])
            self.assertNotIn("since_id", call["arguments"])
            self.assertEqual(call["arguments"]["max_results"], 25)

    def test_refresh_is_one_short_batch_after_search(self):
        st, c = armed([])
        young = {
            "id": "50", "qualified": True, "gone": False, "impressions": 9000,
            "refresh_count": 0, "posted_at": jst_iso(NOW - timedelta(hours=2)),
            "_counted_ts": int((NOW - timedelta(hours=10)).timestamp()),
        }
        old = dict(young, id="51", impressions=100000, posted_at=jst_iso(NOW - timedelta(hours=72)))
        done = dict(young, id="52", impressions=8000, refresh_count=3)
        fresh = dict(young, id="53", impressions=7000, _counted_ts=int((NOW - timedelta(hours=1)).timestamp()))
        posts = {p["id"]: p for p in (young, old, done, fresh)}
        self.assertTrue(due_for_refresh(young, NOW, c))
        self.assertFalse(due_for_refresh(old, NOW, c))
        self.assertFalse(due_for_refresh(done, NOW, c))
        self.assertFalse(due_for_refresh(fresh, NOW, c))
        calls, _info = make_plan(st, posts, {}, NOW, c)
        refresh = [call for call in calls if call["kind"] == "refresh"]
        self.assertEqual(len(refresh), 1)
        self.assertEqual(refresh[0]["arguments"]["ids"], ["50"])
        self.assertLessEqual(len(calls), c["budget"]["max_calls_per_round"])

    def test_seed_file_is_post_ids_only(self):
        ids = open(os.path.join(ROOT, "state", "backfill.json"), encoding="utf-8").read()
        self.assertNotIn("http", ids)
        self.assertIn("2130924287506997420", ids)
        self.assertIn("2132922313863836102", ids)
        self.assertIn("2133000071814013025", ids)


if __name__ == "__main__":
    unittest.main()
