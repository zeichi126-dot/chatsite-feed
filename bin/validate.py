#!/usr/bin/env python3
"""Validate data/chatsite-feed.json. Exit 1 on any problem."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import feed_file, load_config  # noqa: E402
from textutil import exclusion_reason, has_japanese, parse_site  # noqa: E402

TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+09:00$")
NUM = re.compile(r"^\d+$")
URLP = re.compile(r"^https://x\.com/[A-Za-z0-9_]{1,15}/status/\d+$")
HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
SECRET = re.compile(r"(gh[pousr]_[A-Za-z0-9]{20,}|AAAAAAAAAAAAAAAAAAAA|auth_token|ct0=|Bearer\s+[A-Za-z0-9])")
PUBLIC = {
    "id", "url", "handle", "name", "avatar", "posted_at", "lang", "kind",
    "impressions", "likes", "reposts", "replies", "quotes", "bookmarks", "counted_at",
    "text", "sites", "gone",
}
SITE_KEYS = {"url", "domain", "label", "title", "description"}


def main(path=None):
    path = path or feed_file()
    cfg = load_config()
    raw = open(path, "rb").read()
    errs = []
    if len(raw) > 20 * 1024 * 1024:
        errs.append("file larger than 20MB")
    try:
        text = raw.decode("utf-8")
    except UnicodeError:
        errs.append("not utf-8")
        text = ""
    if text and SECRET.search(text):
        errs.append("something that looks like a secret is in the feed")
    try:
        d = json.loads(text) if text else {}
    except json.JSONDecodeError as e:
        print("INVALID: json: %s" % e)
        return 1
    if set(d) != {"generated_at", "count", "posts"}:
        errs.append("top-level keys: %s" % sorted(d))
    if not TS.match(d.get("generated_at", "")):
        errs.append("generated_at format")
    posts = d.get("posts") if isinstance(d.get("posts"), list) else []
    if d.get("count") != len(posts):
        errs.append("count %s != len(posts) %d" % (d.get("count"), len(posts)))
    if len(posts) > cfg["max_posts"]:
        errs.append("more than max_posts")
    ids = set()
    prev = None
    phrases = cfg["exclude_phrases"]
    for p in posts:
        e = []
        if not isinstance(p, dict):
            errs.append("post is not an object")
            continue
        if not (isinstance(p.get("id"), str) and NUM.match(p["id"])):
            e.append("id")
        if p.get("id") in ids:
            e.append("duplicate id")
        ids.add(p.get("id"))
        if not URLP.match(str(p.get("url") or "")):
            e.append("url")
        if not HANDLE.match(str(p.get("handle") or "")):
            e.append("handle")
        if not isinstance(p.get("name"), str):
            e.append("name")
        if not isinstance(p.get("lang"), str):
            e.append("lang")
        for k in ("posted_at", "counted_at"):
            if not TS.match(str(p.get(k) or "")):
                e.append(k)
        if not isinstance(p.get("gone"), bool):
            e.append("gone")
        if p.get("kind") not in ("single", "multi"):
            e.append("kind")
        avatar = p.get("avatar")
        if avatar is not None and not (isinstance(avatar, str) and avatar.startswith("https://") and "twimg.com" in avatar):
            e.append("avatar")
        for k in ("impressions", "likes", "reposts", "replies", "quotes", "bookmarks"):
            v = p.get(k)
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                e.append(k)
        if not isinstance(p.get("text"), str) or not p.get("text", "").strip():
            e.append("text")
        elif not p.get("gone"):
            if not has_japanese(p.get("text") or ""):
                e.append("text is not japanese")
            why = exclusion_reason(p.get("text") or "", phrases, extra=(p.get("name") or "") + "\n" + (p.get("handle") or ""))
            if why:
                e.append("excluded (%s)" % why)
        sites = p.get("sites")
        urls = []
        if not isinstance(sites, list) or not sites:
            e.append("sites")
        else:
            for s in sites:
                if not isinstance(s, dict) or set(s) != SITE_KEYS:
                    e.append("site keys")
                    break
                parsed = parse_site(s.get("url") or "")
                if not parsed or parsed[0] != s.get("url") or parsed[1] != s.get("domain"):
                    e.append("site url")
                    break
                urls.append(s.get("url"))
                for opt in ("label", "title", "description"):
                    if s.get(opt) is not None and not (isinstance(s.get(opt), str) and s.get(opt).strip()):
                        e.append("site " + opt)
            if urls and len(urls) != len(set(urls)):
                e.append("duplicate site url")
            expect = "single" if len(urls) == 1 else "multi" if len(urls) >= 2 else None
            if expect and p.get("kind") != expect:
                e.append("kind does not match site count")
        unknown = set(p) - PUBLIC
        if unknown:
            e.append("unknown keys %s" % sorted(unknown))
        key = (p.get("impressions") if isinstance(p.get("impressions"), int) else -1, p.get("posted_at") or "", p.get("id") or "")
        if prev is not None and key > prev:
            e.append("not impressions-desc")
        prev = key
        if e:
            errs.append("post %s: %s" % (p.get("id"), ", ".join(e)))
            if len(errs) > 40:
                break
    for x in errs[:40]:
        print("INVALID:", x)
    if errs:
        print("feed has %d problem(s)" % len(errs))
        return 1
    print("feed OK: %d posts, %.1f KB" % (len(posts), len(raw) / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
