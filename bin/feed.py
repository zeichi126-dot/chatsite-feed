"""Build data/chatsite-feed.json from qualified posts."""
import json

from common import _atomic_write, feed_file, jst_iso
from textutil import exclusion_reason, has_japanese, is_foreign

# Flat, one post per line, like gofile-feed. Avatars, site descriptions and
# domains are left out so the file stays small for automated readers.
PUBLIC_KEYS = [
    "id", "url", "handle", "name", "posted_at", "kind",
    "impressions", "likes", "reposts", "replies", "quotes", "bookmarks",
    "text", "sites", "gone",
]

PAGES_DATA_URL = "https://zeichi126-dot.github.io/chatsite-feed/data/chatsite-feed.json"
RAW_DATA_URL = "https://raw.githubusercontent.com/zeichi126-dot/chatsite-feed/main/data/chatsite-feed.json"
PAGE_URL = "https://zeichi126-dot.github.io/chatsite-feed/"
# Above this size the feed is also split into data/parts/part-N.json.
SPLIT_BYTES = 300 * 1024
PART_POSTS = 150


def public_post(p):
    q = {k: p.get(k) for k in PUBLIC_KEYS}
    q["gone"] = bool(p.get("gone"))
    sites = []
    for s in p.get("sites") or []:
        if not isinstance(s, dict) or not s.get("url"):
            continue
        sites.append({
            "url": s.get("url"),
            "label": s.get("label") or None,
            "title": s.get("title") or None,
        })
    q["sites"] = sites
    q["kind"] = "multi" if len(sites) >= 2 else "single"
    for k in ("impressions", "likes", "reposts", "replies", "quotes", "bookmarks"):
        v = q.get(k)
        q[k] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    return q


def remember_excluded(st, posts, seen, pid, reason):
    already = seen.get(pid) == reason
    posts.pop(pid, None)
    seen[pid] = reason
    if already:
        return
    bucket = reason if reason in ("minor", "voyeur", "phrase", "foreign", "off-topic", "no-site", "retweet") else "phrase"
    st.setdefault("excluded_counts", {})
    st["excluded_counts"][bucket] = int(st["excluded_counts"].get(bucket) or 0) + 1


def apply_retention(st, posts, seen, now, cfg):
    phrases = cfg["exclude_phrases"]
    for pid in list(posts):
        p = posts[pid]
        extra = (p.get("name") or "") + "\n" + (p.get("handle") or "")
        reason = exclusion_reason(p.get("text") or "", phrases, extra=extra)
        if reason:
            remember_excluded(st, posts, seen, pid, reason)
            continue
        if is_foreign(p.get("text") or "", cfg) or not has_japanese(p.get("text") or ""):
            remember_excluded(st, posts, seen, pid, "foreign")
            continue
        sites = p.get("sites") or []
        if not sites:
            remember_excluded(st, posts, seen, pid, "no-site")
            continue
        if p.get("gone"):
            anchor = p.get("_gone_ts") or now.timestamp()
            if now.timestamp() - anchor > cfg["gone_keep_days"] * 86400:
                del posts[pid]
                seen[pid] = "gone-dropped"
            continue
        p["qualified"] = True
        p["kind"] = "multi" if len(sites) >= 2 else "single"
        seen[pid] = "feed"

    feed_ids = [pid for pid in posts if posts[pid].get("qualified") or posts[pid].get("gone")]
    if len(feed_ids) > cfg["max_posts"]:
        feed_ids.sort(key=lambda pid: (posts[pid].get("impressions") or 0, posts[pid].get("posted_at") or "", pid))
        for pid in feed_ids[:len(feed_ids) - cfg["max_posts"]]:
            del posts[pid]
            seen[pid] = "capped"


def render(generated_at, posts_list):
    body = ",\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in posts_list)
    inner = ("\n" + body + "\n") if body else ""
    return '{"generated_at": %s,\n"count": %d,\n"posts": [%s]}\n' % (
        json.dumps(generated_at), len(posts_list), inner)


def build_feed(st, posts, seen, now, cfg):
    apply_retention(st, posts, seen, now, cfg)
    ordered = [p for p in posts.values() if p.get("qualified") or p.get("gone")]
    ordered.sort(key=lambda p: (
        p.get("impressions") or 0,
        p.get("posted_at") or "",
        p.get("id") or "",
    ), reverse=True)
    out = [public_post(p) for p in ordered]
    gen = jst_iso(now)
    text = render(gen, out)
    while len(text.encode("utf-8")) > cfg["max_feed_bytes"] and out:
        cut = max(1, len(out) // 50)
        for p in out[-cut:]:
            seen[p["id"]] = "capped"
            posts.pop(p["id"], None)
        out = out[:-cut]
        text = render(gen, out)
    _atomic_write(feed_file(), text)
    write_status_and_parts(gen, out, text)
    # No-JS copies for automated readers (index.html MUSE-DATA block, muse.txt, muse.html).
    import muse
    muse.status_update(muse.generate())
    return len(out), len(text.encode("utf-8"))


def parts_dir():
    import os
    from common import root_dir
    return os.path.join(root_dir(), "data", "parts")


def status_file():
    import os
    from common import root_dir
    return os.path.join(root_dir(), "status.json")


def write_status_and_parts(generated_at, posts_list, text):
    """Write status.json (and split part files when the feed is over ~300KB)."""
    import glob
    import os
    size = len(text.encode("utf-8"))
    pdir = parts_dir()
    parts = []
    if size > SPLIT_BYTES:
        os.makedirs(pdir, exist_ok=True)
        chunks = [posts_list[i:i + PART_POSTS] for i in range(0, len(posts_list), PART_POSTS)] or [[]]
        for n, chunk in enumerate(chunks, 1):
            name = "part-%d.json" % n
            body = render(generated_at, chunk)
            body = body.replace('"posts": [', '"part": %d,\n"parts": %d,\n"posts": [' % (n, len(chunks)), 1)
            _atomic_write(os.path.join(pdir, name), body)
            parts.append({
                "pages": PAGES_DATA_URL.replace("data/chatsite-feed.json", "data/parts/" + name),
                "raw": RAW_DATA_URL.replace("data/chatsite-feed.json", "data/parts/" + name),
            })
        keep = {"part-%d.json" % n for n in range(1, len(chunks) + 1)}
    else:
        keep = set()
    for old in glob.glob(os.path.join(pdir, "part-*.json")):
        if os.path.basename(old) not in keep:
            os.remove(old)
    if os.path.isdir(pdir) and not os.listdir(pdir):
        os.rmdir(pdir)
    single = sum(1 for p in posts_list if p.get("kind") == "single")
    multi = sum(1 for p in posts_list if p.get("kind") == "multi")
    status = {
        "generatedAt": generated_at,
        "count": len(posts_list),
        "singleCount": single,
        "multiCount": multi,
        "bytes": size,
        "dataUrl": PAGES_DATA_URL,
        "rawDataUrl": RAW_DATA_URL,
        "pageUrl": PAGE_URL,
        "parts": parts,
    }
    _atomic_write(status_file(), json.dumps(status, ensure_ascii=False, indent=1) + "\n")
