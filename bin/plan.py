#!/usr/bin/env python3
"""Print the X calls for this round as one JSON object on stdout.

  bin/plan.py --new-run --publish-if-done
  bin/plan.py --new-run --max-calls N

The scripts never call X. An agent runs the printed calls with CallDynamicTool
and passes the result files to bin/ingest.py.

Read-saving rules:
- The seeded post ids are fetched first, 25 per get_posts_by_ids call.
- Search uses a broad OR query, max_results 25, and a since_id watermark
  (high_water) so a later run does not read those posts again.
- Impression refresh is one batch, only for posts younger than 48h, at most
  a few times, and only after the backfill queue is empty.
- No call is planned when today's reads-left is below account_reserve (300)
  or when this collector's daily cap is spent.
"""
import json
import os
import sys
import uuid
from datetime import timedelta

from common import (Lock, _atomic_write, block_reason, budget_remaining_today, budget_roll,
                    jst_iso, load_all, load_config, log, minute_cap, now_utc, parse_iso,
                    plan_file, report_calls, save_all, snowflake_id_at, x_time_iso)

# Field lists are JSON arrays, matching the x connector this account already uses.
# author_id is requested via expansions. Putting it in post.fields is rejected.
POST_FIELDS = ["created_at", "entities", "public_metrics", "note_post", "text", "id", "lang", "referenced_tweets"]
EXPANSIONS = ["author_id", "referenced_tweets.id"]
USER_FIELDS = ["username", "name", "id", "profile_image_url"]
COMMON_ARGS = {"post.fields": POST_FIELDS, "expansions": EXPANSIONS, "user.fields": USER_FIELDS}


def start_run(st, now, cfg, cap=None):
    rem = budget_remaining_today(st, cfg, now)
    allowance = min(cfg["budget"]["max_calls_per_run"], rem)
    if cap is not None:
        allowance = min(allowance, cap)
    st["run"] = {
        "id": now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6],
        "started_at": jst_iso(now),
        "allowance": allowance,
        "used": 0,
        "round": 0,
        "pages": 0,
        "forwarded": [],
        "search_new": 0,
        "new_posts": 0,
        "closed": False,
    }
    return st["run"]


def _cursor_young(slot, now, cfg):
    oldest = parse_iso((slot or {}).get("oldest_at"))
    if oldest is None:
        return True
    limit = (float(cfg["bootstrap_lookback_hours"]) + 6) * 3600.0
    return (now - oldest).total_seconds() <= limit


def search_arguments(q, mode, now, cfg, slot=None):
    args = {
        "query": q["query"],
        "max_results": cfg["max_results"],
        "sort_order": cfg["sort_order"],
    }
    if mode == "next":
        slot = slot or {}
        args["next_token"] = slot.get("token")
        if slot.get("since_id"):
            args["since_id"] = str(slot["since_id"])
        elif slot.get("start_time"):
            args["start_time"] = slot["start_time"]
    elif q.get("high_water"):
        args["since_id"] = str(q["high_water"])
    else:
        args["start_time"] = x_time_iso(now - timedelta(hours=cfg["bootstrap_lookback_hours"]))
    args.update(COMMON_ARGS)
    return args


def eligible_backfill(st, posts, seen):
    out = []
    for pid in st.get("backfill") or []:
        pid = str(pid)
        if not pid.isdigit() or pid in posts:
            continue
        if seen.get(pid) in ("minor", "voyeur", "phrase", "foreign", "retweet", "missing", "unresolved", "off-topic", "no-site", "feed"):
            continue
        out.append(pid)
    out.sort(key=lambda s: int(s), reverse=True)
    return out


def due_for_refresh(post, now, cfg):
    if not post or post.get("gone") or not post.get("qualified"):
        return False
    ref = cfg["refresh"]
    if int(post.get("refresh_count") or 0) >= int(ref["max_times"]):
        return False
    counted = post.get("_counted_ts") or 0
    if now.timestamp() - counted < float(ref["min_interval_hours"]) * 3600.0:
        return False
    posted = parse_iso(post.get("posted_at"))
    if posted is None:
        return False
    age_h = (now - posted).total_seconds() / 3600.0
    return 0 <= age_h <= float(ref["max_age_hours"])


def _chunks(ids, size):
    ids = list(ids)
    out = []
    while ids:
        out.append(ids[:size])
        ids = ids[size:]
    return out


def make_plan(st, posts, seen, now, cfg):
    """Choose calls. Does not write files. Returns (calls, info)."""
    run = st.get("run") or start_run(st, now, cfg)
    why = block_reason(st, cfg, now)
    rem_day = budget_remaining_today(st, cfg, now)
    cap_min = minute_cap(st, now)
    avail = max(0, min(int(run["allowance"]) - int(run["used"]), cfg["budget"]["max_calls_per_round"], rem_day))
    if cap_min is not None:
        avail = min(avail, cap_min)
    info = {"wait_seconds": None, "reason": None, "budget_left_today": rem_day}

    def finish(calls):
        for i, c in enumerate(calls):
            c["call_id"] = "C%d" % (i + 1)
        info["done"] = not calls and not info["wait_seconds"]
        return calls, info

    if why:
        info["reason"] = why
        return finish([])
    if avail <= 0 and cap_min == 0:
        info["wait_seconds"] = 60
        info["reason"] = "minute-budget"
        return finish([])
    if avail <= 0:
        info["reason"] = "budget"
        return finish([])

    calls = []

    def add(kind, tool, args, **extra):
        if len(calls) >= avail:
            return False
        calls.append(dict(kind=kind, tool=tool, arguments=args, **extra))
        return True

    backfill = eligible_backfill(st, posts, seen)
    if backfill:
        for chunk in _chunks(backfill, cfg["batch_size"]):
            if not add("backfill", "get_posts_by_ids", dict({"ids": chunk}, **COMMON_ARGS), ids=chunk):
                break
        # Finish the seeded ids before spending a read on search.
        if not calls:
            info["reason"] = "nothing-due"
        return finish(calls)

    forwarded = set(run.get("forwarded") or [])
    order = sorted(st.get("queries") or {}, key=lambda k: ((st["queries"][k].get("last_forward_at") or ""), k))
    n_forward = 0
    for key in order:
        if len(calls) >= avail or n_forward >= cfg["searches_per_run"]:
            break
        q = st["queries"][key]
        cursor = q.get("cursor") or None
        if cursor and cursor.get("token") and _cursor_young(cursor, now, cfg):
            add("search", "search_posts_all", search_arguments(q, "next", now, cfg, cursor),
                query_key=key, page="next", slot="cursor",
                since_id=cursor.get("since_id"), start_time=cursor.get("start_time"))
            n_forward += 1
            continue
        if cursor and not _cursor_young(cursor, now, cfg):
            q["cursor"] = None
        if key in forwarded:
            continue
        args = search_arguments(q, "forward", now, cfg)
        add("search", "search_posts_all", args, query_key=key, page="forward",
            since_id=args.get("since_id"), start_time=args.get("start_time"))
        n_forward += 1

    if int(run.get("pages") or 0) < cfg["max_pages_per_sweep"]:
        for key in order:
            if len(calls) >= avail:
                break
            q = st["queries"][key]
            backlog = q.get("backlog") or None
            if not backlog or not backlog.get("token"):
                continue
            if not _cursor_young(backlog, now, cfg):
                q["backlog"] = None
                continue
            add("search", "search_posts_all", search_arguments(q, "next", now, cfg, backlog),
                query_key=key, page="next", slot="backlog",
                since_id=backlog.get("since_id"), start_time=backlog.get("start_time"))

    pend = sorted(st.get("pending") or {}, key=lambda pid: (
        (st["pending"][pid] or {}).get("first_seen", 0),
        int(pid) if str(pid).isdigit() else 0,
    ))
    if pend and len(calls) < avail:
        oldest = min((st["pending"][i] or {}).get("first_seen", now.timestamp()) for i in pend)
        waited_h = max(0.0, (now.timestamp() - oldest) / 3600.0)
        allow_short = waited_h >= float(cfg["partial_batch_max_wait_hours"])
        batch = cfg["batch_size"]
        forced = any((st["pending"][i] or {}).get("force") for i in pend)
        if len(pend) >= batch or allow_short or forced:
            chunk = pend[:batch]
            add("hydrate", "get_posts_by_ids", dict({"ids": [str(i) for i in chunk]}, **COMMON_ARGS),
                ids=[str(i) for i in chunk])

    if len(calls) < avail:
        due = []
        pending = set(st.get("pending") or {})
        for pid, post in posts.items():
            if pid in pending or not due_for_refresh(post, now, cfg):
                continue
            due.append((post.get("impressions") or 0, pid))
        due.sort(key=lambda t: (-t[0], -int(t[1]) if str(t[1]).isdigit() else 0))
        top = [pid for _, pid in due[:cfg["refresh"]["per_run"]]]
        if top:
            chunk = top[:cfg["batch_size"]]
            add("refresh", "get_posts_by_ids", dict({"ids": chunk}, **COMMON_ARGS), ids=chunk)

    if not calls:
        info["reason"] = "nothing-due"
    return finish(calls)


def _next_step(calls, info):
    if calls:
        files = " ".join("%s=<file>" % c["call_id"] for c in calls)
        return ("Make every call below with CallDynamicTool(namespace='x', toolName=<tool>, "
                "arguments=<arguments>, write_to_file=true) in one parallel batch. Copy arguments "
                "verbatim. Do not add calls, do not open the linked sites, and do not put more than "
                "25 ids in a call. Then run: python3 bin/ingest.py --publish-if-done " + files)
    if info.get("wait_seconds"):
        return "Minute budget is empty. Wait 60 seconds, then run: python3 bin/plan.py"
    if "--publish-if-done" in sys.argv:
        return "No X calls. Publishing now (see output below)."
    return "No X calls. Run: bash bin/publish.sh"


def print_plan(st, posts, seen, now, cfg=None):
    cfg = cfg or load_config()
    run = st.get("run") or start_run(st, now, cfg)
    calls, info = make_plan(st, posts, seen, now, cfg)
    if info["done"] and not run.get("closed"):
        run["closed"] = True
        st.setdefault("stats", {}).setdefault("runs", [])
        st["stats"]["runs"] = (st["stats"]["runs"] + [{
            "id": run.get("id"),
            "started_at": run.get("started_at"),
            "used": run.get("used", 0),
            "new_posts": run.get("new_posts", 0),
            "search_new": run.get("search_new", 0),
        }])[-48:]
    stored = {}
    for c in calls:
        stored[c["call_id"]] = {k: v for k, v in c.items() if k != "arguments"}
    _atomic_write(plan_file(), json.dumps({
        "run_id": run.get("id"),
        "round": int(run.get("round") or 0) + 1,
        "calls": stored,
    }, ensure_ascii=False, indent=1) + "\n")
    out = {
        "run_id": run.get("id"),
        "round": int(run.get("round") or 0) + 1,
        "calls_this_run": int(run.get("used") or 0),
        "run_allowance": run.get("allowance"),
        "budget_left_today": info["budget_left_today"],
        "backfill": len(eligible_backfill(st, posts, seen)),
        "pending": len(st.get("pending") or {}),
        "done": info["done"],
        "next_step": _next_step(calls, info),
        "calls": [{"call_id": c["call_id"], "tool": c["tool"], "arguments": c["arguments"]} for c in calls],
    }
    if info.get("wait_seconds"):
        out["wait_seconds"] = info["wait_seconds"]
        out["done"] = False
    if info.get("reason"):
        out["reason"] = info["reason"]
    print(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    report_calls(run)
    return calls


def publish_if_done(calls):
    import subprocess
    if "--publish-if-done" in sys.argv and calls is not None and len(calls) == 0:
        sys.stdout.flush()
        subprocess.run(["bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "publish.sh")], check=True)


def main():
    cfg = load_config()
    with Lock():
        st, posts, seen = load_all(cfg)
        now = now_utc()
        budget_roll(st, now)
        cap = None
        if "--max-calls" in sys.argv:
            cap = int(sys.argv[sys.argv.index("--max-calls") + 1])
        if "--new-run" in sys.argv or not st.get("run"):
            start_run(st, now, cfg, cap)
        calls = print_plan(st, posts, seen, now, cfg)
        save_all(st, posts, seen)
    publish_if_done(calls)


if __name__ == "__main__":
    main()
