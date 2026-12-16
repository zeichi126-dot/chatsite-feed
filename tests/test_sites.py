"""Single vs multi, labels, OGP, and what counts as a site URL."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin"))
from common import load_config  # noqa: E402
from textutil import (apply_labels, collect_sites, display_text, host_matches, kind_of,  # noqa: E402
                      on_topic, parse_site, topic_hit)

CFG = load_config()


def post(text, urls, **extra):
    entities = []
    for i, u in enumerate(urls):
        entities.append({
            "url": "https://t.co/x%d" % i,
            "expanded_url": u["url"],
            "title": u.get("title"),
            "description": u.get("description"),
        })
    body = text
    for i, u in enumerate(urls):
        body = body.replace("{%d}" % i, "https://t.co/x%d" % i)
    out = {"id": "1", "text": body, "entities": {"urls": entities}, "lang": "ja"}
    out.update(extra)
    return out


class SiteParseTest(unittest.TestCase):
    def test_skips_x_and_media_and_big_platforms(self):
        for url in ("https://x.com/am4/status/1", "https://twitter.com/i/web/status/1",
                    "https://t.co/abc", "https://pbs.twimg.com/media/x.jpg",
                    "https://video.twimg.com/a.mp4", "https://youtu.be/abc",
                    "https://www.youtube.com/watch?v=1"):
            self.assertIsNone(parse_site(url), url)

    def test_normalizes_host_and_slash(self):
        norm, domain = parse_site("https://www.chat.am4.app/")
        self.assertEqual(norm, "https://chat.am4.app")
        self.assertEqual(domain, "chat.am4.app")

    def test_known_domain_patterns(self):
        self.assertTrue(host_matches("setlog.pics", ["setlog.*"]))
        self.assertTrue(host_matches("log.setlog.cc", ["setlog.*"]))
        self.assertFalse(host_matches("notsetlog.cc", ["setlog.*"]))
        self.assertTrue(host_matches("foo.workers.dev", ["*.workers.dev"]))
        self.assertTrue(host_matches("workers.dev", ["*.workers.dev"]))
        self.assertTrue(host_matches("8585.yarimoku.app", CFG["known_domains"]))


class ClassifyTest(unittest.TestCase):
    def test_single_ignores_x_link_and_keeps_ogp(self):
        raw = post(
            "日本人しかマッチングできない可愛いランダムチャット作ってみたのでぜひ...! {0}",
            [{"url": "https://chat.am4.app/", "title": "AM4", "description": "かわいいランダムチャット"}],
        )
        raw["entities"]["urls"].append({
            "url": "https://t.co/pic",
            "expanded_url": "https://pbs.twimg.com/media/a.jpg",
        })
        sites = apply_labels(collect_sites(raw), display_text(raw))
        self.assertEqual(kind_of(sites), "single")
        self.assertEqual(sites[0]["url"], "https://chat.am4.app")
        self.assertEqual(sites[0]["title"], "AM4")
        self.assertEqual(sites[0]["description"], "かわいいランダムチャット")

    def test_multi_labels_from_bracket_lines(self):
        text = "\n".join([
            "自分用のランダムチャットメモ",
            "【だれかとチャット】 {0}",
            "【ヤリもく専用】 {1}",
            "【ランダムで見せ合い】 {2}",
            "【MBTIマッチ】 {3}",
            "【猫のやつ】 {4}",
        ])
        urls = [
            {"url": "https://darekato.pengu.info/"},
            {"url": "https://8585.yarimoku.app/s/qwwwkfqo"},
            {"url": "https://twing.wiki/misekkooo"},
            {"url": "https://enaso.neocities.org/mbti_match", "title": "MBTIマッチ"},
            {"url": "https://twostrangers.social"},
        ]
        raw = post(text, urls)
        shown = display_text(raw)
        sites = apply_labels(collect_sites(raw), shown)
        self.assertEqual(kind_of(sites), "multi")
        self.assertEqual([s["label"] for s in sites],
                         ["だれかとチャット", "ヤリもく専用", "ランダムで見せ合い", "MBTIマッチ", "猫のやつ"])
        self.assertEqual(sites[3]["title"], "MBTIマッチ")
        self.assertEqual(len({s["url"] for s in sites}), 5)

    def test_note_and_quote_count(self):
        raw = {
            "id": "9",
            "text": "夜ふかし用のランダムチャット",
            "note_post": {
                "text": "長いメモ\n【本家】 https://twing.wiki/home\n【やりモク専用】 https://yarimoku.app/a",
                "entities": {"urls": [
                    {"url": "https://t.co/n1", "expanded_url": "https://twing.wiki/home", "title": "本家"},
                    {"url": "https://t.co/n2", "expanded_url": "https://yarimoku.app/a", "description": "専用"},
                ]},
            },
            "_quoted": [{
                "text": "引用 https://chat.am4.app/room",
                "entities": {"urls": [{"expanded_url": "https://chat.am4.app/room", "title": "引用先"}]},
            }],
        }
        shown = display_text(raw)
        self.assertIn("長いメモ", shown)
        self.assertNotIn("夜ふかし", shown)
        sites = apply_labels(collect_sites(raw), shown)
        urls = [s["url"] for s in sites]
        self.assertIn("https://twing.wiki/home", urls)
        self.assertIn("https://yarimoku.app/a", urls)
        self.assertIn("https://chat.am4.app/room", urls)
        self.assertEqual(kind_of(sites), "multi")
        by = {s["url"]: s for s in sites}
        self.assertEqual(by["https://twing.wiki/home"]["label"], "本家")
        self.assertEqual(by["https://twing.wiki/home"]["title"], "本家")
        self.assertEqual(by["https://yarimoku.app/a"]["description"], "専用")

    def test_same_card_is_not_two_sites(self):
        raw = {"id": "3", "text": "ランダムチャット {0}", "entities": {"urls": [{
            "url": "https://t.co/z",
            "expanded_url": "https://momentary.link/pyvxU4",
            "unwound_url": "https://example.com/landing",
            "title": "card",
        }]}}
        raw["text"] = "ランダムチャット https://t.co/z"
        sites = collect_sites(raw)
        self.assertEqual([s["url"] for s in sites], ["https://momentary.link/pyvxU4"])
        self.assertEqual(sites[0]["title"], "card")

    def test_topic_gate(self):
        self.assertTrue(topic_hit("可愛いランダムチャット"))
        self.assertTrue(topic_hit("１対１で話そう"))
        self.assertTrue(on_topic("こちら", ["twing.wiki"], CFG))
        self.assertFalse(on_topic("今日の天気", ["example.com"], CFG))
        self.assertTrue(on_topic("ランダムチャット作った", ["example.com"], CFG))
        self.assertTrue(on_topic("作りました", ["foo.workers.dev"], CFG))
        self.assertFalse(on_topic("今日の日記", ["foo.github.io"], CFG))


if __name__ == "__main__":
    unittest.main()
