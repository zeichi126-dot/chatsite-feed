#!/usr/bin/env python3
"""Put post ids from a sites CSV onto the backfill queue.

  python3 bin/seed.py sites.csv

Reads the post_url column only. Does not copy post text into the repo and
does not call X. Ids already in the feed stay there; they are not re-queued.
"""
import csv
import json
import re
import sys

from common import Lock, load_all, load_config, save_all

EXTRA = ["2132922313863836102", "2133000071814013025"]


def ids_from_csv(path):
    ids = []
    seen = set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            url = row.get("post_url") or ""
            m = re.search(r"/status/(\d+)", url)
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            ids.append(m.group(1))
    return ids


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: python3 bin/seed.py <sites.csv>")
    found = ids_from_csv(sys.argv[1])
    cfg = load_config()
    with Lock():
        st, posts, seen = load_all(cfg)
        have = set(posts) | {i for i, why in seen.items() if why in ("feed", "missing", "minor", "voyeur", "phrase", "foreign", "retweet")}
        merged = []
        known = set()
        for pid in list(st.get("backfill") or []) + found + EXTRA:
            if pid in known or pid in have or not str(pid).isdigit():
                continue
            known.add(pid)
            merged.append(pid)
        merged.sort(key=lambda s: int(s), reverse=True)
        st["backfill"] = merged
        save_all(st, posts, seen)
    print("backfill %d ids (%d from csv)" % (len(merged), len(found)))


if __name__ == "__main__":
    main()
