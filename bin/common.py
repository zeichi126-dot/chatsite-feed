#!/usr/bin/env python3
"""Shared helpers. These scripts never call X and never open the linked sites.

X data arrives only as result files an agent saved from the x MCP tools.
No secrets are stored here.
"""
import fcntl
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

DEFAULT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JST = timezone(timedelta(hours=9))

# The account allows 30 reads/minute, shared with the user's other tools.
ROUND_HARD_MAX = 8
BATCH_HARD_MAX = 25

DEFAULTS = {
    "search_queries": [],
    "known_domains": [],
    "platform_domains": [],
    "require_japanese": True,
    "exclude_phrases": [],
    "sort_order": "recency",
    "batch_size": 25,
    "max_results": 25,
    "max_pages_per_sweep": 2,
    "searches_per_run": 2,
    "bootstrap_lookback_hours": 72,
    "partial_batch_max_wait_hours": 6,
    "refresh": {
        "max_age_hours": 48,
        "max_times": 3,
        "min_interval_hours": 8,
        "per_run": 25,
    },
    "gone_keep_days": 7,
    "max_posts": 5000,
    "max_feed_bytes": 19_500_000,
    "budget": {
        "daily_calls": 80,
        "max_calls_per_round": 4,
        "max_calls_per_run": 6,
        "account_reserve": 300,
    },
}

READS_RE = re.compile(
    r"X reads left for this user:\s*(\d+) of (\d+) this minute.*?(\d+) of (\d+) today",
    re.S,
)
FULL_TEXT_RE = re.compile(r"Full text:\s*(\S+?\.txt)")
TERMINAL_SEEN = {
    "minor", "voyeur", "phrase", "foreign", "retweet", "missing", "unresolved",
    "off-topic", "no-site", "feed",
}


def root_dir():
    return os.environ.get("CHATSITE_FEED_ROOT") or DEFAULT_ROOT


def p(*parts):
    return os.path.join(root_dir(), *parts)


def state_dir():
    return p("state")


def config_file():
    return p("config.json")


def state_file():
    return p("state", "state.json")


def posts_file():
    return p("state", "posts.json")


def seen_file():
    return p("state", "seen.json")


def plan_file():
    return p("state", "plan.json")


def backfill_file():
    return p("state", "backfill.json")


def feed_file():
    return p("data", "chatsite-feed.json")


def lock_file():
    return p("state", ".lock")


def now_utc():
    return datetime.now(timezone.utc)


def jst_iso(dt):
    return dt.astimezone(JST).strftime("%Y-%m-%dT%H:%M:%S+09:00")


def parse_iso(s):
    if not s:
        return None
    s = str(s).strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        s2 = re.sub(r"\.\d+", "", s)
        try:
            return datetime.fromisoformat(s2)
        except ValueError:
            return None


def snowflake_id_at(dt):
    """Smallest X post id whose timestamp is dt."""
    ms = int(dt.timestamp() * 1000)
    return (ms - 1288834974657) << 22


def snowflake_time(sid):
    try:
        n = int(sid)
    except (TypeError, ValueError):
        return None
    if n < 10 ** 15:
        return None
    ms = (n >> 22) + 1288834974657
    return datetime.fromtimestamp(ms / 1000.0, timezone.utc)


def x_time_iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def as_int(v):
    """Parse a metric. Booleans are not numbers."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip())
    return None


class Lock:
    def __enter__(self):
        os.makedirs(state_dir(), exist_ok=True)
        self.f = open(lock_file(), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def _atomic_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def dump_lines(obj_dict):
    """One entry per line so git diffs stay small."""
    keys = sorted(obj_dict.keys(), key=lambda s: int(s) if str(s).isdigit() else str(s))
    if not keys:
        return "{}\n"
    lines = [
        json.dumps(k, ensure_ascii=False) + ": " + json.dumps(obj_dict[k], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for k in keys
    ]
    return "{\n" + ",\n".join(lines) + "\n}\n"


def _str_list(value):
    out = []
    for item in value or []:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
    return out


def normalize_config(raw):
    cfg = dict(DEFAULTS)
    raw = raw or {}
    for k, v in raw.items():
        if k == "budget" and isinstance(v, dict):
            b = dict(DEFAULTS["budget"])
            b.update(v)
            cfg["budget"] = b
        elif k == "refresh" and isinstance(v, dict):
            r = dict(DEFAULTS["refresh"])
            r.update(v)
            cfg["refresh"] = r
        else:
            cfg[k] = v
    queries = []
    for i, q in enumerate(cfg.get("search_queries") or []):
        if isinstance(q, str) and q.strip():
            queries.append({"key": "q%d" % (i + 1), "query": q.strip()})
        elif isinstance(q, dict) and str(q.get("query") or "").strip():
            key = str(q.get("key") or ("q%d" % (i + 1))).strip()
            queries.append({"key": key, "query": str(q["query"]).strip()})
    cfg["search_queries"] = queries
    cfg["known_domains"] = _str_list(cfg.get("known_domains"))
    cfg["platform_domains"] = _str_list(cfg.get("platform_domains"))
    cfg["exclude_phrases"] = _str_list(cfg.get("exclude_phrases"))
    cfg["require_japanese"] = bool(cfg.get("require_japanese", True))
    sort = str(cfg.get("sort_order") or "recency")
    cfg["sort_order"] = sort if sort in ("recency", "relevancy") else "recency"
    cfg["batch_size"] = max(1, min(BATCH_HARD_MAX, int(cfg["batch_size"])))
    cfg["max_results"] = max(1, min(BATCH_HARD_MAX, int(cfg["max_results"])))
    cfg["max_pages_per_sweep"] = max(1, int(cfg["max_pages_per_sweep"]))
    cfg["searches_per_run"] = max(1, int(cfg["searches_per_run"]))
    cfg["bootstrap_lookback_hours"] = max(1, int(cfg["bootstrap_lookback_hours"]))
    cfg["partial_batch_max_wait_hours"] = max(0, float(cfg["partial_batch_max_wait_hours"]))
    cfg["gone_keep_days"] = max(0, int(cfg["gone_keep_days"]))
    cfg["max_posts"] = max(1, int(cfg["max_posts"]))
    cfg["max_feed_bytes"] = max(1000, int(cfg["max_feed_bytes"]))
    ref = cfg["refresh"]
    ref["max_age_hours"] = max(1, float(ref["max_age_hours"]))
    ref["max_times"] = max(0, int(ref["max_times"]))
    ref["min_interval_hours"] = max(0, float(ref["min_interval_hours"]))
    ref["per_run"] = max(1, min(BATCH_HARD_MAX, int(ref["per_run"])))
    b = cfg["budget"]
    b["daily_calls"] = max(0, int(b["daily_calls"]))
    b["max_calls_per_round"] = max(1, min(ROUND_HARD_MAX, int(b["max_calls_per_round"])))
    b["max_calls_per_run"] = max(1, int(b["max_calls_per_run"]))
    b["account_reserve"] = max(0, int(b["account_reserve"]))
    return cfg


def load_config():
    return normalize_config(_read_json(config_file(), {}))


def default_state(cfg):
    queries = {}
    for q in cfg["search_queries"]:
        queries[q["key"]] = {
            "query": q["query"],
            "high_water": None,
            "cursor": None,
            "backlog": None,
            "last_forward_at": None,
        }
    return {
        "version": 1,
        "queries": queries,
        "budget": {
            "utc_day": None,
            "used": 0,
            "reads_left_today": None,
            "reads_left_minute": None,
            "observed_at": None,
            "history": {},
        },
        "run": None,
        "pending": {},
        "excluded_counts": {
            "minor": 0, "voyeur": 0, "phrase": 0, "foreign": 0,
            "off-topic": 0, "no-site": 0, "retweet": 0,
        },
        "errors": [],
        "stats": {"runs": []},
    }


def _sync_queries(st, cfg):
    """Keep per-query watermarks. A changed query string drops only its cursor."""
    cur = st.setdefault("queries", {})
    want = {q["key"]: q["query"] for q in cfg["search_queries"]}
    for key in list(cur):
        if key not in want:
            del cur[key]
    for key, query in want.items():
        q = cur.setdefault(key, {})
        if q.get("query") not in (None, query):
            q["cursor"] = None
            q["backlog"] = None
        q["query"] = query
        q.setdefault("high_water", None)
        q.setdefault("cursor", None)
        q.setdefault("backlog", None)
        q.setdefault("last_forward_at", None)


def load_backfill():
    raw = _read_json(backfill_file(), [])
    ids = []
    seen = set()
    for item in raw or []:
        s = str(item).strip()
        if s.isdigit() and s not in seen:
            seen.add(s)
            ids.append(s)
    ids.sort(key=lambda s: int(s), reverse=True)
    return ids


def load_all(cfg=None):
    cfg = cfg or load_config()
    st = _read_json(state_file(), None) or default_state(cfg)
    st.setdefault("pending", {})
    st.setdefault("errors", [])
    st.setdefault("stats", {"runs": []})
    st.setdefault("excluded_counts", {})
    for k in ("minor", "voyeur", "phrase", "foreign", "off-topic", "no-site", "retweet"):
        st["excluded_counts"].setdefault(k, 0)
    _sync_queries(st, cfg)
    st.setdefault("budget", default_state(cfg)["budget"])
    st["backfill"] = load_backfill()
    posts = _read_json(posts_file(), {})
    seen = _read_json(seen_file(), {})
    return st, posts, seen


def save_all(st, posts, seen):
    os.makedirs(state_dir(), exist_ok=True)
    backfill = list(st.get("backfill") or [])
    stored = {k: v for k, v in st.items() if k != "backfill"}
    _atomic_write(state_file(), json.dumps(stored, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    _atomic_write(posts_file(), dump_lines(posts))
    _atomic_write(seen_file(), dump_lines(seen))
    _atomic_write(backfill_file(), json.dumps(backfill, ensure_ascii=False, indent=1) + "\n")


def budget_roll(st, now=None):
    """Reset the daily counter at 00:00 UTC. The X day is shared with other tools."""
    now = now or now_utc()
    day = now.strftime("%Y-%m-%d")
    b = st.setdefault("budget", {})
    if b.get("utc_day") != day:
        if b.get("utc_day"):
            b.setdefault("history", {})[b["utc_day"]] = b.get("used", 0)
            for d in sorted(b["history"])[:-14]:
                del b["history"][d]
        b["utc_day"] = day
        b["used"] = 0
        b["reads_left_today"] = None
        b["reads_left_minute"] = None
    return b


def block_reason(st, cfg, now=None):
    """Why this collector must not call X, or None if a call is still allowed."""
    b = budget_roll(st, now)
    left = b.get("reads_left_today")
    if left is not None and int(left) < int(cfg["budget"]["account_reserve"]):
        return "account-reserve"
    if int(cfg["budget"]["daily_calls"]) - int(b.get("used") or 0) <= 0:
        return "budget"
    return None


def budget_remaining_today(st, cfg, now=None):
    if block_reason(st, cfg, now):
        return 0
    b = budget_roll(st, now)
    return max(0, int(cfg["budget"]["daily_calls"]) - int(b.get("used") or 0))


def minute_cap(st, now):
    """Reads left this minute, or None if the observation is stale."""
    b = st.get("budget") or {}
    if b.get("reads_left_minute") is None:
        return None
    obs = parse_iso(b.get("observed_at"))
    if obs is None or (now - obs).total_seconds() > 55:
        return None
    return int(b["reads_left_minute"])


def extract_json_values(s):
    dec = json.JSONDecoder()
    vals = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] not in "{[":
            i += 1
            continue
        try:
            obj, end = dec.raw_decode(s, i)
        except json.JSONDecodeError:
            i += 1
            continue
        vals.append(obj)
        i = end
    return vals


def _richness(post):
    score = 0
    if isinstance(post, dict):
        if post.get("entities"):
            score += 4
        if post.get("public_metrics"):
            score += 2
        if post.get("author_id"):
            score += 1
        if post.get("created_at"):
            score += 1
        if post.get("note_post") or post.get("note_tweet"):
            score += 2
        if post.get("text"):
            score += 1
    return score


def _merge_post(a, b):
    if _richness(b) > _richness(a):
        a, b = b, a
    out = dict(a)
    for k, v in b.items():
        if out.get(k) in (None, "", [], {}):
            out[k] = v
    return out


def merge_x_payloads(vals):
    """Merge every X-shaped object in a result file. Unrelated JSON is ignored."""
    datas, errors, users, tweets, metas = [], [], [], [], []
    saw = False
    for v in vals:
        if isinstance(v, list):
            if v and all(isinstance(x, dict) and "id" in x for x in v):
                datas.append(v)
                saw = True
            continue
        if not isinstance(v, dict):
            continue
        if not any(k in v for k in ("data", "meta", "errors", "includes")):
            continue
        saw = True
        d = v.get("data")
        if isinstance(d, dict):
            datas.append([d])
        elif isinstance(d, list):
            datas.append(d)
        if v.get("errors"):
            err = v["errors"]
            errors.extend(err if isinstance(err, list) else [err])
        inc = v.get("includes") or {}
        if isinstance(inc, dict):
            if inc.get("users"):
                users.extend(inc["users"])
            tweets.extend(inc.get("tweets") or [])
            tweets.extend(inc.get("posts") or [])
        if isinstance(v.get("meta"), dict):
            metas.append(v["meta"])
    if not saw:
        return None
    by_id = {}
    order = []
    for batch in datas:
        for post in batch:
            if not isinstance(post, dict) or "id" not in post:
                continue
            pid = str(post["id"])
            if pid not in by_id:
                order.append(pid)
                by_id[pid] = post
            else:
                by_id[pid] = _merge_post(by_id[pid], post)
    meta = {}
    for m in metas:
        meta.update(m)
    user_by_id = {}
    for u in users:
        if isinstance(u, dict) and u.get("id") is not None:
            user_by_id[str(u["id"])] = u
    tweet_by_id = {}
    for t in tweets:
        if isinstance(t, dict) and t.get("id") is not None:
            tweet_by_id[str(t["id"])] = t
    return {
        "data": [by_id[i] for i in order],
        "errors": errors,
        "includes": {"users": list(user_by_id.values()), "tweets": list(tweet_by_id.values())},
        "meta": meta,
    }


def parse_result_text(s):
    rm = READS_RE.search(s or "")
    rmin = int(rm.group(1)) if rm else None
    rday = int(rm.group(3)) if rm else None
    obj = merge_x_payloads(extract_json_values(s or ""))
    return obj, rmin, rday


def read_raw(path):
    """Return (payload or None, reads_left_minute, reads_left_today, raw_text).

    Follows a 'Full text:' pointer when write_to_file truncated the result.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        s = f.read()
    seen_paths = {os.path.abspath(path)}
    for _ in range(3):
        m = FULL_TEXT_RE.search(s)
        if not m:
            break
        nxt = m.group(1)
        if not os.path.isabs(nxt):
            nxt = os.path.join(os.path.dirname(os.path.abspath(path)), nxt)
        nxt = os.path.abspath(nxt)
        if nxt in seen_paths or not os.path.exists(nxt):
            break
        seen_paths.add(nxt)
        with open(nxt, encoding="utf-8", errors="replace") as f:
            s = f.read()
    obj, rmin, rday = parse_result_text(s)
    return obj, rmin, rday, s


def log(*a):
    print(*a, file=sys.stderr)


def report_calls(run):
    """Stable line. The number is how many X calls this run has used so far."""
    log("calls this run: %d" % int((run or {}).get("used") or 0))
