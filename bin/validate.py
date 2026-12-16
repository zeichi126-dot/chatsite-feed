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
    "id", "url", "handle", "name", "posted_at", "kind",
    "impressions", "likes", "reposts", "replies", "quotes", "bookmarks",
    "text", "sites", "gone",
}
SITE_KEYS = {"url", "label", "title"}
# Soft size target for automated readers (Meta Muse etc.). Above it the feed is
# split into data/parts/part-N.json, which are listed in status.json.
SOFT_MAX_BYTES = 300 * 1024
HARD_MAX_BYTES = 20 * 1024 * 1024
PAGES_DATA_URL = "https://zeichi126-dot.github.io/chatsite-feed/data/chatsite-feed.json"
RAW_DATA_URL = "https://raw.githubusercontent.com/zeichi126-dot/chatsite-feed/main/data/chatsite-feed.json"
PAGE_URL = "https://zeichi126-dot.github.io/chatsite-feed/"


def check_lines(text, posts):
    """Every post must sit on its own line: header lines, then one JSON object per post."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    errs = []
    if len(lines) < 4 or lines[0] != '{"generated_at": %s,' % json.dumps(json.loads(text).get("generated_at")) \
            or not lines[2].startswith('"posts": ['):
        return ["layout: expected generated_at / count / posts header lines"]
    body = lines[3:-1]
    if lines[-1] != "]}" and not (not posts and lines[2] == '"posts": []}'):
        errs.append("layout: last line must be ]}")
    if len(body) != len(posts):
        errs.append("layout: %d post lines for %d posts (one post per line)" % (len(body), len(posts)))
    for i, line in enumerate(body):
        item = line[:-1] if line.endswith(",") else line
        try:
            obj = json.loads(item)
        except json.JSONDecodeError:
            errs.append("layout: line %d is not one JSON post" % (i + 4))
            continue
        if i < len(posts) and obj != posts[i]:
            errs.append("layout: line %d does not match posts[%d]" % (i + 4, i))
        if i < len(body) - 1 and not line.endswith(","):
            errs.append("layout: line %d missing comma" % (i + 4))
    return errs


def check_status(size, feed, posts):
    import os
    from feed import parts_dir, status_file
    errs = []
    try:
        st = json.load(open(status_file(), encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return ["status.json missing or invalid: %s" % e]
    if st.get("generatedAt") != feed.get("generated_at"):
        errs.append("status.json generatedAt differs from feed")
    if st.get("count") != len(posts):
        errs.append("status.json count differs from feed")
    if st.get("singleCount") != sum(1 for p in posts if isinstance(p, dict) and p.get("kind") == "single"):
        errs.append("status.json singleCount differs from feed")
    if st.get("multiCount") != sum(1 for p in posts if isinstance(p, dict) and p.get("kind") == "multi"):
        errs.append("status.json multiCount differs from feed")
    if st.get("dataUrl") != PAGES_DATA_URL or st.get("rawDataUrl") != RAW_DATA_URL or st.get("pageUrl") != PAGE_URL:
        errs.append("status.json URLs wrong")
    parts = st.get("parts")
    if not isinstance(parts, list):
        return errs + ["status.json parts must be a list"]
    if size > SOFT_MAX_BYTES and not parts:
        errs.append("feed is %.1f KB (> 300 KB) but has no split parts" % (size / 1024.0))
    if size <= SOFT_MAX_BYTES and parts:
        errs.append("feed is under 300 KB but status.json lists parts")
    joined = []
    for n, part in enumerate(parts, 1):
        name = "part-%d.json" % n
        if not isinstance(part, dict) or not str(part.get("pages", "")).endswith("data/parts/" + name) \
                or not str(part.get("raw", "")).endswith("data/parts/" + name):
            errs.append("status.json part %d URLs wrong" % n)
            continue
        try:
            pd = json.load(open(os.path.join(parts_dir(), name), encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            errs.append("%s missing or invalid: %s" % (name, e))
            continue
        if pd.get("part") != n or pd.get("parts") != len(parts) or pd.get("count") != len(pd.get("posts") or []):
            errs.append("%s header wrong" % name)
        joined.extend(pd.get("posts") or [])
    if parts and joined != posts:
        errs.append("split parts do not add up to the feed")
    return errs


def check_muse(feed):
    """index.html MUSE-DATA block, muse.txt, muse.html and status.json Muse URLs match the feed."""
    import os
    from common import root_dir
    import muse
    errs = []
    root = root_dir()
    # Before the first publish with Muse output there is nothing to check.
    if not os.path.exists(os.path.join(root, "muse.txt")) and not os.path.exists(os.path.join(root, "index.html")):
        return []
    posts = feed.get("posts") or []
    top = posts[:muse.INDEX_TOP]

    def ids_in(text):
        return re.findall(r'<article class="muse-post" id="muse-(\d+)">', text)

    try:
        page = open(os.path.join(root, "index.html"), encoding="utf-8").read()
    except OSError as e:
        return ["index.html missing: %s" % e]
    if page.count(muse.START) != 1 or page.count(muse.END) != 1:
        errs.append("index.html must contain exactly one MUSE-DATA:START/END marker pair")
    else:
        block = page[page.index(muse.START):page.index(muse.END)]
        if ids_in(block) != [p["id"] for p in top]:
            errs.append("index.html MUSE-DATA block does not list the top posts in feed order")
        if muse.header_line(feed, len(top)) not in html_unescape(block):
            errs.append("index.html MUSE-DATA header is stale")
        if 'getElementById("muse-data").style.display="none"' not in block:
            errs.append("index.html MUSE-DATA block is not hidden when JS runs")
    try:
        txt = open(os.path.join(root, "muse.txt"), encoding="utf-8").read()
    except (OSError, UnicodeError) as e:
        txt = None
        errs.append("muse.txt missing or not UTF-8: %s" % e)
    if txt is not None:
        ranks = re.findall(r"^#(\d+) \[", txt, re.M)
        if ranks != [str(i) for i in range(1, len(posts) + 1)]:
            errs.append("muse.txt does not list every post in feed order")
        if not txt.startswith(muse.header_line(feed)):
            errs.append("muse.txt header is stale")
        for p in posts:
            if (p.get("text") or "") not in txt:
                errs.append("muse.txt is missing text of post %s" % p.get("id"))
                break
    try:
        mh = open(os.path.join(root, "muse.html"), encoding="utf-8").read()
    except OSError as e:
        mh = None
        errs.append("muse.html missing: %s" % e)
    if mh is not None:
        if ids_in(mh) != [p["id"] for p in posts]:
            errs.append("muse.html does not list every post in feed order")
        if re.search(r"<script\b", mh, re.I):
            errs.append("muse.html must not contain scripts")
        if muse.header_line(feed) not in html_unescape(mh):
            errs.append("muse.html header is stale")
    try:
        st = json.load(open(os.path.join(root, "status.json"), encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        st = {}
    for k, v in muse.MUSE_URLS.items():
        if st.get(k) != v:
            errs.append("status.json %s wrong" % k)
    parts = st.get("museParts")
    if not isinstance(parts, list):
        errs.append("status.json museParts must be a list")
    else:
        big = txt is not None and len(txt.encode("utf-8")) > muse.SPLIT_BYTES
        if big and not parts:
            errs.append("muse.txt is over 300 KB but has no muse parts")
        if not big and parts:
            errs.append("muse.txt is under 300 KB but status.json lists muse parts")
        for n, part in enumerate(parts, 1):
            if not os.path.exists(os.path.join(muse.muse_parts_dir(), "part-%d.txt" % n)):
                errs.append("muse/part-%d.txt missing" % n)
    return errs


def html_unescape(s):
    import html
    return html.unescape(s)


def main(path=None):
    path = path or feed_file()
    cfg = load_config()
    raw = open(path, "rb").read()
    errs = []
    if len(raw) > HARD_MAX_BYTES:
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
        if not TS.match(str(p.get("posted_at") or "")):
            e.append("posted_at")
        if not isinstance(p.get("gone"), bool):
            e.append("gone")
        if p.get("kind") not in ("single", "multi"):
            e.append("kind")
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
                if not parsed or parsed[0] != s.get("url"):
                    e.append("site url")
                    break
                urls.append(s.get("url"))
                for opt in ("label", "title"):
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
    errs.extend(check_lines(text, posts))
    errs.extend(check_status(len(raw), d, posts))
    if path == feed_file() or os.path.abspath(path) == os.path.abspath(feed_file()):
        errs.extend(check_muse(d))
    for x in errs[:40]:
        print("INVALID:", x)
    if errs:
        print("feed has %d problem(s)" % len(errs))
        return 1
    print("feed OK: %d posts, %.1f KB" % (len(posts), len(raw) / 1024.0))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
