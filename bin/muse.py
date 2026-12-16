#!/usr/bin/env python3
"""Pre-rendered, no-JavaScript copies of the feed for readers that do not run JS (e.g. Meta Muse).

Writes, from data/chatsite-feed.json:
- index.html: the block between <!-- MUSE-DATA:START --> and <!-- MUSE-DATA:END -->
  (top INDEX_TOP posts; hidden by an inline script when JS runs, so the viewer looks unchanged)
- muse.txt: plain UTF-8 text, full list
- muse.html: simple static HTML, no JS, full list
- muse/part-N.txt when muse.txt would exceed ~300KB
Never calls X. Never opens the linked sites.
"""
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import _atomic_write, feed_file, root_dir  # noqa: E402

START = "<!-- MUSE-DATA:START -->"
END = "<!-- MUSE-DATA:END -->"
INDEX_TOP = 300
SPLIT_BYTES = 300 * 1024
PART_POSTS = 200
BASE_PAGES = "https://zeichi126-dot.github.io/chatsite-feed/"
BASE_RAW = "https://raw.githubusercontent.com/zeichi126-dot/chatsite-feed/main/"

MUSE_URLS = {
    "museTextUrl": BASE_PAGES + "muse.txt",
    "museTextRawUrl": BASE_RAW + "muse.txt",
    "museHtmlUrl": BASE_PAGES + "muse.html",
    "museHtmlRawUrl": BASE_RAW + "muse.html",
}


def muse_parts_dir():
    return os.path.join(root_dir(), "muse")


def _n(v):
    try:
        return "{:,}".format(int(v))
    except (TypeError, ValueError):
        return "0"


def _when(iso):
    m = re.match(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d)", str(iso or ""))
    return "%s %s JST" % (m.group(1), m.group(2)) if m else str(iso or "")


def kind_label(p):
    return "まとめ" if p.get("kind") == "multi" else "1サイト"


def header_line(feed, shown=None):
    posts = feed.get("posts") or []
    single = sum(1 for p in posts if p.get("kind") == "single")
    multi = sum(1 for p in posts if p.get("kind") == "multi")
    s = "チャットサイト紹介 一覧（インプレッション順） 更新 %s 件数 %d（1サイト %d / まとめ %d）" % (
        _when(feed.get("generated_at")), len(posts), single, multi)
    if shown is not None and shown < len(posts):
        s += " ※ここには上位 %d 件。全件は %s" % (shown, MUSE_URLS["museTextUrl"])
    return s


LINKS_LINE = "JSON: %s | status: %sstatus.json | text: %s | html: %s | page: %s" % (
    BASE_PAGES + "data/chatsite-feed.json", BASE_PAGES, MUSE_URLS["museTextUrl"], MUSE_URLS["museHtmlUrl"], BASE_PAGES)


def site_text(s):
    bits = [b for b in (s.get("label"), s.get("title")) if b]
    return (" / ".join(bits) + " " if bits else "") + str(s.get("url") or "")


def post_lines(rank, p):
    out = [
        "#%d [%s] @%s（%s） %s" % (rank, kind_label(p), p.get("handle", ""), p.get("name", ""), _when(p.get("posted_at"))),
        "インプレッション %s / いいね %s / リポスト %s / ブックマーク %s%s" % (
            _n(p.get("impressions")), _n(p.get("likes")), _n(p.get("reposts")), _n(p.get("bookmarks")),
            " / 削除済み" if p.get("gone") else ""),
        "ポスト: %s" % p.get("url", ""),
        "本文:",
    ]
    out.extend((p.get("text") or "").split("\n"))
    sites = p.get("sites") or []
    out.append("サイト（%d）:" % len(sites))
    for s in sites:
        out.append("- " + site_text(s))
    return out


def render_text(feed, limit=None, title=None):
    posts = feed.get("posts") or []
    use = posts[:limit] if limit else posts
    lines = [title or header_line(feed, len(use) if limit else None), LINKS_LINE, ""]
    for i, p in enumerate(use):
        rank = posts.index(p) + 1 if limit else i + 1
        lines.extend(post_lines(rank, p))
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _e(v):
    return html.escape(str(v if v is not None else ""), quote=True)


def post_html(rank, p, indent=""):
    e = _e
    rows = ['%s<article class="muse-post" id="muse-%s">' % (indent, e(p.get("id")))]
    rows.append('%s<h3>#%d [%s] <a href="https://x.com/%s">@%s</a>（%s）</h3>' % (
        indent, rank, kind_label(p), e(p.get("handle")), e(p.get("handle")), e(p.get("name"))))
    rows.append('%s<p>投稿 %s ｜ インプレッション %s ｜ いいね %s ｜ リポスト %s ｜ ブックマーク %s%s ｜ <a href="%s">ポストを開く</a></p>' % (
        indent, e(_when(p.get("posted_at"))), _n(p.get("impressions")), _n(p.get("likes")),
        _n(p.get("reposts")), _n(p.get("bookmarks")), " ｜ 削除済み" if p.get("gone") else "", e(p.get("url"))))
    rows.append('%s<p class="muse-text">%s</p>' % (indent, e(p.get("text")).replace("\n", "<br>\n")))
    rows.append("%s<ul>" % indent)
    for s in p.get("sites") or []:
        bits = [e(b) for b in (s.get("label"), s.get("title")) if b]
        label = (" ｜ ".join(bits) + " ｜ ") if bits else ""
        rows.append('%s<li>%s<a href="%s">%s</a></li>' % (indent, label, e(s.get("url")), e(s.get("url"))))
    rows.append("%s</ul>" % indent)
    rows.append("%s</article>" % indent)
    return "\n".join(rows)


def links_html():
    return ('<p>JSON: <a href="%s">%s</a> ｜ status: <a href="%sstatus.json">%sstatus.json</a> ｜ '
            'text: <a href="%s">%s</a> ｜ html: <a href="%s">%s</a></p>') % (
        BASE_PAGES + "data/chatsite-feed.json", BASE_PAGES + "data/chatsite-feed.json",
        BASE_PAGES, BASE_PAGES, MUSE_URLS["museTextUrl"], MUSE_URLS["museTextUrl"],
        MUSE_URLS["museHtmlUrl"], MUSE_URLS["museHtmlUrl"])


def render_index_block(feed):
    posts = feed.get("posts") or []
    use = posts[:INDEX_TOP]
    out = [START,
           '<section id="muse-data">',
           "<h2>" + _e(header_line(feed, len(use))) + "</h2>",
           links_html()]
    for i, p in enumerate(use, 1):
        out.append(post_html(i, p))
    out.append("</section>")
    # Hide the block as soon as it is parsed when JavaScript runs, so the viewer looks exactly as before.
    out.append('<script>document.getElementById("muse-data").style.display="none";<' + '/script>')
    out.append(END)
    return "\n".join(out)


def render_muse_html(feed):
    posts = feed.get("posts") or []
    out = ["<!doctype html>", '<html lang="ja">', "<head>", '<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<title>チャットサイト紹介 一覧（テキスト版）</title>",
           "<style>body{font-family:sans-serif;line-height:1.6;max-width:900px;margin:0 auto;padding:12px}"
           "article{border-top:1px solid #ccc;padding:8px 0}h3{margin:4px 0;font-size:1em}.muse-text{white-space:normal}</style>",
           "</head>", "<body>", START,
           "<h1>" + _e(header_line(feed)) + "</h1>",
           links_html()]
    for i, p in enumerate(posts, 1):
        out.append(post_html(i, p))
    out.append(END)
    out.extend(["</body>", "</html>"])
    return "\n".join(out) + "\n"


def load_feed():
    with open(feed_file(), encoding="utf-8") as f:
        return json.load(f)


def generate(feed=None):
    import glob
    feed = feed or load_feed()
    root = root_dir()
    posts = feed.get("posts") or []

    index_path = os.path.join(root, "index.html")
    page = None
    if os.path.exists(index_path):
        with open(index_path, encoding="utf-8") as f:
            page = f.read()
    block = render_index_block(feed)
    if page is None:
        pass
    elif START in page and END in page:
        a = page.index(START)
        b = page.index(END) + len(END)
        new_page = page[:a] + block + page[b:]
    else:
        new_page = page.replace("</body>", block + "\n</body>", 1)
    if page is not None and new_page != page:
        _atomic_write(index_path, new_page)

    text = render_text(feed)
    _atomic_write(os.path.join(root, "muse.txt"), text)
    _atomic_write(os.path.join(root, "muse.html"), render_muse_html(feed))

    pdir = muse_parts_dir()
    parts = []
    if len(text.encode("utf-8")) > SPLIT_BYTES:
        os.makedirs(pdir, exist_ok=True)
        n_parts = (len(posts) + PART_POSTS - 1) // PART_POSTS
        for n in range(1, n_parts + 1):
            chunk = posts[n * PART_POSTS - PART_POSTS:n * PART_POSTS]
            lines = ["チャットサイト紹介 一覧 part %d/%d 更新 %s" % (n, n_parts, _when(feed.get("generated_at"))), ""]
            for j, p in enumerate(chunk):
                lines.extend(post_lines((n - 1) * PART_POSTS + j + 1, p))
                lines.append("")
            name = "part-%d.txt" % n
            _atomic_write(os.path.join(pdir, name), "\n".join(lines).rstrip("\n") + "\n")
            parts.append({"pages": BASE_PAGES + "muse/" + name, "raw": BASE_RAW + "muse/" + name})
        keep = {"part-%d.txt" % n for n in range(1, n_parts + 1)}
    else:
        keep = set()
    for old in glob.glob(os.path.join(pdir, "part-*.txt")):
        if os.path.basename(old) not in keep:
            os.remove(old)
    if os.path.isdir(pdir) and not os.listdir(pdir):
        os.rmdir(pdir)
    return {"museParts": parts}


def status_update(extra):
    from feed import status_file
    path = status_file()
    try:
        with open(path, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, json.JSONDecodeError):
        return
    st.update(MUSE_URLS)
    st.update(extra)
    _atomic_write(path, json.dumps(st, ensure_ascii=False, indent=1) + "\n")


def main():
    status_update(generate())
    print("muse output regenerated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
