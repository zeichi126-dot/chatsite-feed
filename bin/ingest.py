#!/usr/bin/env python3
"""Merge X result files into state, rewrite the feed, print the next plan.

  bin/ingest.py --publish-if-done C1=<path> C2=<path>
  bin/ingest.py --rebuild          # retention + fresh generated_at, no X data
  bin/ingest.py --reads-left=MIN/TODAY   # optional, if the result file has no reads line

A result file may be prose plus several JSON objects. Truncated files that say
'Full text: <path>' are read from that path. Linked sites are never opened.
"""
import json
import os
import re
import sys

from common import (Lock, as_int, budget_roll, jst_iso, load_all, load_config, log, now_utc,
                    parse_iso, plan_file, read_raw, report_calls, save_all, snowflake_time)
from feed import build_feed, remember_excluded
from textutil import (apply_labels, clean_avatar, collect_sites, display_text, exclusion_reason,
                      is_foreign, is_retweet, kind_of, on_topic, topic_blob)

def err(st, msg):
    log("WARN:", msg)
    st["errors"] = (st.get("errors") or [])[-29:] + [{"at": jst_iso(now_utc()), "msg": msg[:500]}]


def attach_quoted(post, obj):
    """Copy quoted posts from includes onto the post so their links count."""
    if not isinstance(post, dict):
        return post
    inc = (obj or {}).get("includes") or {}
    by_id = {}
    for t in (inc.get("tweets") or []) + (inc.get("posts") or []):
        if isinstance(t, dict) and t.get("id") is not None:
            by_id[str(t["id"])] = t
    found = []
    for r in (post.get("referenced_tweets") or post.get("referenced_posts") or []):
        if isinstance(r, dict) and r.get("type") == "quoted":
            t = by_id.get(str(r.get("id") or ""))
            if t:
                found.append(t)
    if found:
        post["_quoted"] = found
    return post


def users_of(obj):
    out = {}
    for u in ((obj.get("includes") or {}).get("users") or []):
        if isinstance(u, dict) and u.get("id") is not None:
            out[str(u["id"])] = u
    return out


def _metrics(post):
    m = post.get("public_metrics") or {}
    if not isinstance(m, dict):
        m = {}
    return {
        "impressions": as_int(m.get("impression_count")),
        "likes": as_int(m.get("like_count")),
        "reposts": as_int(m.get("retweet_count")),
        "replies": as_int(m.get("reply_count")),
        "quotes": as_int(m.get("quote_count")),
        "bookmarks": as_int(m.get("bookmark_count")),
    }


def _apply_metrics(rec, post, now, overwrite_zero=False):
    for k, v in _metrics(post).items():
        if v is None:
            rec.setdefault(k, 0)
            continue
        if v == 0 and not overwrite_zero and (rec.get(k) or 0) > 0:
            continue
        rec[k] = v
    if any(v is not None for v in _metrics(post).values()):
        rec["counted_at"] = jst_iso(now)
        rec["_counted_ts"] = int(now.timestamp())
    return rec


def merge_sites(old, new):
    """Union of site lists. The newly observed order wins; missing OGP is filled in."""
    by = {}
    order = []
    for s in (new or []):
        u = s.get("url")
        if not u:
            continue
        if u not in by:
            order.append(u)
            by[u] = dict(s)
        else:
            _fill(by[u], s)
    for s in (old or []):
        u = s.get("url")
        if not u:
            continue
        if u not in by:
            order.append(u)
            by[u] = dict(s)
        else:
            _fill(by[u], s)
    return [by[u] for u in order]


def _fill(cur, extra):
    for k in ("label", "title", "description", "domain"):
        if not cur.get(k) and extra.get(k):
            cur[k] = extra[k]


def _drop_backfill(st, pid):
    st["backfill"] = [i for i in (st.get("backfill") or []) if str(i) != str(pid)]


def build_record(post, users, now, cfg):
    """Return (record, None) or (None, reason). Does not keep text for a rejection."""
    if not isinstance(post, dict) or post.get("id") is None:
        return None, "no-site"
    if is_retweet(post):
        return None, "retweet"
    text = display_text(post)
    user = users.get(str(post.get("author_id") or "")) or {}
    name = user.get("name") or ""
    handle = user.get("username") or "i"
    extra = "%s\n%s" % (name, handle)
    why = exclusion_reason(topic_blob(post, text), cfg["exclude_phrases"], extra=extra)
    if why:
        return None, why
    if is_foreign(text, cfg):
        return None, "foreign"
    sites = apply_labels(collect_sites(post), text)
    if not sites:
        return None, "no-site"
    blob = topic_blob(post, text)
    if not on_topic(blob, [s["domain"] for s in sites], cfg):
        return None, "off-topic"
    created = parse_iso(post.get("created_at")) or snowflake_time(post.get("id")) or now
    pid = str(post["id"])
    rec = {
        "id": pid,
        "url": "https://x.com/%s/status/%s" % (handle, pid),
        "handle": handle,
        "name": name if isinstance(name, str) else "",
        "avatar": clean_avatar(user.get("profile_image_url")),
        "posted_at": jst_iso(created),
        "lang": post.get("lang") if isinstance(post.get("lang"), str) else "",
        "text": text[:25000],
        "sites": sites,
        "kind": kind_of(sites),
        "gone": False,
        "qualified": True,
        "refresh_count": 0,
    }
    _apply_metrics(rec, post, now, overwrite_zero=True)
    for k in ("impressions", "likes", "reposts", "replies", "quotes", "bookmarks"):
        if rec.get(k) is None:
            rec[k] = 0
    if "counted_at" not in rec:
        rec["counted_at"] = jst_iso(now)
        rec["_counted_ts"] = int(now.timestamp())
    return rec, None


def consider(st, posts, seen, post, users, now, cfg, source):
    pid = str(post.get("id"))
    prev_seen = seen.get(pid)
    if prev_seen in ("minor", "voyeur", "phrase", "foreign", "retweet", "missing", "unresolved"):
        _drop_backfill(st, pid)
        return prev_seen
    prev = posts.get(pid)
    rec, why = build_record(post, users, now, cfg)
    if why:
        if prev and prev.get("qualified") and why in ("no-site", "off-topic"):
            _apply_metrics(prev, post, now)
            if source == "refresh":
                prev["refresh_count"] = int(prev.get("refresh_count") or 0) + 1
            _drop_backfill(st, pid)
            st.get("pending", {}).pop(pid, None)
            return "metrics"
        remember_excluded(st, posts, seen, pid, why)
        _drop_backfill(st, pid)
        st.get("pending", {}).pop(pid, None)
        return why
    if prev:
        rec["refresh_count"] = int(prev.get("refresh_count") or 0)
        if source == "refresh":
            rec["refresh_count"] += 1
        rec["sites"] = merge_sites(prev.get("sites"), rec["sites"])
        rec["kind"] = kind_of(rec["sites"])
        if not rec.get("avatar"):
            rec["avatar"] = prev.get("avatar")
        if (prev.get("impressions") or 0) > (rec.get("impressions") or 0) and source != "refresh":
            # A thin search payload should not wipe a known count.
            if not (post.get("public_metrics") or {}):
                for k in ("impressions", "likes", "reposts", "replies", "quotes", "bookmarks", "counted_at", "_counted_ts"):
                    if prev.get(k) is not None:
                        rec[k] = prev[k]
    rec["qualified"] = True
    posts[pid] = rec
    seen[pid] = "feed"
    _drop_backfill(st, pid)
    st.get("pending", {}).pop(pid, None)
    return "feed"


URL_LIKE_RE = re.compile(r"https?://|t\.co/|(?:[a-z0-9-]+\.)+(?:com|net|org|dev|app|io|wiki|link|sh|jp|me|info|xyz|site|live|cc|pics|social|co)(?:/|\b)", re.I)


def links_unreadable(post):
    """True when X returned the post without its link entities (connector gap).

    Such a post still shows t.co links in its text, but nothing says where they go.
    """
    if not isinstance(post, dict):
        return False
    if isinstance(post.get("entities"), dict):
        return False
    note = post.get("note_post") or post.get("note_tweet")
    if isinstance(note, dict) and isinstance(note.get("entities"), dict):
        return False
    text = (post.get("text") or "") + "\n" + ((note or {}).get("text") or "" if isinstance(note, dict) else "")
    return bool(URL_LIKE_RE.search(text))


def _queue(st, pid, now, force=False):
    entry = st.setdefault("pending", {}).setdefault(pid, {"first_seen": int(now.timestamp()), "tries": 0})
    if force:
        entry["force"] = True
    return entry


def _maybe_queue(st, post, now, cfg, action, source="search", query_key=None):
    """Queue a post for get_posts_by_ids when its links could not be read.

    - Search result without link entities: always queued, whatever the text says,
      as long as it is Japanese and shows a link (every post from a url:/domain
      query counts). Looked up in the next plan round of the same run.
    - Otherwise a keyword post whose links did not expand is hydrated later, in a batch.
    """
    pid = str(post.get("id"))
    if source == "search" and action in ("no-site", "off-topic", "foreign") and links_unreadable(post):
        from textutil import display_text, has_japanese, is_retweet
        if is_retweet(post):
            return
        text = display_text(post)
        jp = has_japanese(text) or str(post.get("lang") or "") == "ja"
        if jp or (query_key and "domain" in str(query_key)):
            _queue(st, pid, now, force=True)
        return
    if action != "no-site":
        return
    from textutil import display_text, topic_hit
    text = display_text(post)
    if not topic_hit(text):
        return
    if "http" not in text and "t.co" not in text:
        return
    _queue(st, pid, now)


def _newest_id(ids, meta):
    cands = [str(x) for x in (meta.get("newest_id"),) if x and str(x).isdigit()]
    cands += [i for i in ids if str(i).isdigit()]
    if not cands:
        return None
    return max(cands, key=lambda s: int(s))


def _post_time(post):
    created = parse_iso(post.get("created_at"))
    if created is not None:
        return created
    return snowflake_time(post.get("id"))


def _bump_water(q, newest):
    if newest and str(newest).isdigit():
        cur = q.get("high_water")
        if not cur or int(newest) > int(cur):
            q["high_water"] = str(newest)


def absorb_search(st, posts, seen, obj, now, cfg, spec, run):
    data = [p for p in (obj.get("data") or []) if isinstance(p, dict)]
    users = users_of(obj)
    key = spec.get("query_key") or (next(iter(st.get("queries") or {}), None))
    q = st["queries"].get(key) or {}
    ids = [str(p["id"]) for p in data if p.get("id") is not None]
    before = set(seen)
    new_n = len([i for i in ids if i not in before])
    run["search_new"] = int(run.get("search_new") or 0) + new_n
    run["pages"] = int(run.get("pages") or 0) + 1
    if spec.get("page") == "forward":
        run.setdefault("forwarded", [])
        if key and key not in run["forwarded"]:
            run["forwarded"].append(key)
        q["last_forward_at"] = jst_iso(now)
    counts = {}
    for p in data:
        action = consider(st, posts, seen, attach_quoted(p, obj), users, now, cfg, "search")
        counts[action] = counts.get(action, 0) + 1
        if action == "feed" and str(p.get("id")) not in before:
            run["new_posts"] = int(run.get("new_posts") or 0) + 1
        _maybe_queue(st, p, now, cfg, action, "search", key)
    meta = obj.get("meta") if isinstance(obj.get("meta"), dict) else {}
    newest = _newest_id(ids, meta)
    _bump_water(q, newest)
    if spec.get("page") == "forward" and not data and not q.get("high_water"):
        from common import snowflake_id_at
        q["high_water"] = str(snowflake_id_at(now))
    token = meta.get("next_token") or meta.get("pagination_token")
    oldest = None
    for p in data:
        created = _post_time(p)
        if created is not None and (oldest is None or created < oldest):
            oldest = created
    full = bool(token) and len(data) >= cfg["max_results"]
    slot_name = spec.get("slot")
    if spec.get("page") == "forward":
        slot_name = "backlog" if spec.get("start_time") and not spec.get("since_id") else "cursor"
    young = True
    if oldest is not None:
        limit = (float(cfg["bootstrap_lookback_hours"]) + 6) * 3600.0
        young = (now - oldest).total_seconds() <= limit
    if full and young and slot_name in ("cursor", "backlog"):
        q[slot_name] = {
            "token": token,
            "since_id": spec.get("since_id"),
            "start_time": spec.get("start_time"),
            "oldest_at": jst_iso(oldest) if oldest else None,
        }
    elif slot_name in ("cursor", "backlog"):
        q[slot_name] = None
    if key:
        st["queries"][key] = q
    log("search %s %s: %d posts, %d new, %s" % (key, spec.get("page"), len(ids), new_n, counts))
    return counts


def _error_ids(obj):
    out = []
    for e in obj.get("errors") or []:
        if not isinstance(e, dict):
            continue
        if e.get("resource_type") not in ("post", "tweet", None) and e.get("resource_id") is None:
            continue
        rid = str(e.get("resource_id") or "")
        title = (e.get("title") or e.get("detail") or "").lower()
        if rid and ("not found" in title or "could not find" in title or e.get("type") == "resource-not-found" or not title):
            if rid.isdigit():
                out.append(rid)
    return out


def absorb_lookup(st, posts, seen, obj, now, cfg, spec, run):
    data = [p for p in (obj.get("data") or []) if isinstance(p, dict)]
    users = users_of(obj)
    found = set()
    before_posts = set(posts)
    source = spec.get("kind") or "backfill"
    for p in data:
        if p.get("id") is None:
            continue
        pid = str(p["id"])
        found.add(pid)
        full = attach_quoted(p, obj)
        was_pending = dict((st.get("pending") or {}).get(pid) or {})
        action = consider(st, posts, seen, full, users, now, cfg, source)
        if action == "feed" and pid not in before_posts:
            run["new_posts"] = int(run.get("new_posts") or 0) + 1
        if source == "hydrate" and was_pending.get("force") and action != "feed" and links_unreadable(full):
            # The by-id lookup also came back without link entities: not confirmed yet.
            tries = int(was_pending.get("tries") or 0) + 1
            if tries < 3:
                entry = _queue(st, pid, now, force=True)
                entry["tries"] = tries
                entry["first_seen"] = was_pending.get("first_seen", entry["first_seen"])
            else:
                seen[pid] = "unresolved"
            continue
        _maybe_queue(st, p, now, cfg, action, source)
    asked = [str(i) for i in (spec.get("ids") or [])]
    for rid in _error_ids(obj):
        if rid in found:
            continue
        found.add(rid)
        _drop_backfill(st, rid)
        st.get("pending", {}).pop(rid, None)
        if rid in posts and posts[rid].get("qualified"):
            posts[rid]["gone"] = True
            posts[rid]["_gone_ts"] = int(now.timestamp())
            seen[rid] = "feed"
        else:
            posts.pop(rid, None)
            seen[rid] = "missing"
    for pid in asked:
        if pid in found:
            continue
        _drop_backfill(st, pid)
        pe = (st.get("pending") or {}).get(pid)
        if pe:
            pe["tries"] = int(pe.get("tries") or 0) + 1
            if pe["tries"] >= 3:
                st["pending"].pop(pid, None)
                seen[pid] = "unresolved"
            continue
        # A backfill id that came back in neither data nor errors: don't spin forever.
        st.setdefault("pending", {}).setdefault(pid, {"first_seen": int(now.timestamp()), "tries": 0})
        st["pending"][pid]["tries"] = int(st["pending"][pid].get("tries") or 0) + 1
        if st["pending"][pid]["tries"] >= 3:
            st["pending"].pop(pid, None)
            seen[pid] = "unresolved"


def main():
    cfg = load_config()
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rebuild = "--rebuild" in sys.argv
    with Lock():
        st, posts, seen = load_all(cfg)
        now = now_utc()
        b = budget_roll(st, now)
        run = st.get("run") or {}
        try:
            plan = json.load(open(plan_file(), encoding="utf-8"))
        except FileNotFoundError:
            plan = {"calls": {}}
        for a in sys.argv[1:]:
            m = re.match(r"--reads-left=(\d+)/(\d+)$", a)
            if m:
                b["reads_left_minute"], b["reads_left_today"] = int(m.group(1)), int(m.group(2))
                b["observed_at"] = jst_iso(now)
        loaded = []
        if not rebuild:
            for a in args:
                if "=" not in a:
                    sys.exit("argument must be CALL_ID=FILE, got %r" % a)
                cid, path = a.split("=", 1)
                spec = (plan.get("calls") or {}).get(cid)
                if not spec:
                    err(st, "unknown call id %s (not in current plan) - skipped" % cid)
                    continue
                if not os.path.exists(path):
                    err(st, "missing file for %s: %s" % (cid, path))
                    continue
                obj, rmin, rday, raw = read_raw(path)
                b["used"] = int(b.get("used") or 0) + 1
                run["used"] = int(run.get("used") or 0) + 1
                if rday is not None:
                    b["reads_left_today"] = rday
                    b["reads_left_minute"] = rmin
                    b["observed_at"] = jst_iso(now)
                if obj is None:
                    err(st, "%s (%s) returned no usable JSON: %s" % (cid, spec.get("kind"), raw[:300].replace("\n", " ")))
                    continue
                loaded.append((cid, spec, obj))
            for cid, spec, obj in loaded:
                if spec.get("kind") == "search":
                    absorb_search(st, posts, seen, obj, now, cfg, spec, run)
                else:
                    absorb_lookup(st, posts, seen, obj, now, cfg, spec, run)
            if loaded:
                run["round"] = int(run.get("round") or 0) + 1
            st["run"] = run or None

        n_posts, size = build_feed(st, posts, seen, now, cfg)
        log("summary: files %d, feed %d posts (%.1f KB), backfill %d, pending %d, excluded %s, today %d/%d, reads left today %s"
            % (len(loaded), n_posts, size / 1024.0, len(st.get("backfill") or []), len(st.get("pending") or {}),
               json.dumps(st.get("excluded_counts") or {}, ensure_ascii=False),
               b.get("used") or 0, cfg["budget"]["daily_calls"], b.get("reads_left_today")))
        calls = None
        if rebuild or "--no-plan" in sys.argv:
            report_calls(st.get("run"))
        else:
            from plan import print_plan
            calls = print_plan(st, posts, seen, now, cfg)
        save_all(st, posts, seen)
    if calls is not None:
        from plan import publish_if_done
        publish_if_done(calls)


if __name__ == "__main__":
    main()
