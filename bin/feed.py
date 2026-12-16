"""Build data/chatsite-feed.json from qualified posts."""
import json

from common import _atomic_write, feed_file, jst_iso
from textutil import exclusion_reason, has_japanese, is_foreign

PUBLIC_KEYS = [
    "id", "url", "handle", "name", "avatar", "posted_at", "lang", "kind",
    "impressions", "likes", "reposts", "replies", "quotes", "bookmarks", "counted_at",
    "text", "sites", "gone",
]


def public_post(p):
    q = {k: p.get(k) for k in PUBLIC_KEYS}
    q["gone"] = bool(p.get("gone"))
    q["avatar"] = p.get("avatar") or None
    sites = []
    for s in p.get("sites") or []:
        if not isinstance(s, dict) or not s.get("url"):
            continue
        sites.append({
            "url": s.get("url"),
            "domain": s.get("domain"),
            "label": s.get("label") or None,
            "title": s.get("title") or None,
            "description": s.get("description") or None,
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
    return len(out), len(text.encode("utf-8"))
