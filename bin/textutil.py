"""Site links, labels, Japanese check, and exclusion rules.

Safety exclusions are hard-coded. They are not read from config.json and cannot
be turned off by editing that file. exclude_phrases is the only editable list.

This module never fetches a URL. Hosts are classified by name only. OGP title
and description are copied from entities.urls already present in the X payload.
"""
import re
import unicodedata
from urllib.parse import urlparse

URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.I)
HASHTAG_RE = re.compile(r"[#＃][^\s#＃]+")
MENTION_RE = re.compile(r"@[A-Za-z0-9_]+")
TRAIL_PUNCT = ".,);:!?\"'」』、。>]"
LABEL_RE = re.compile(r"【([^】]{1,40})】")

# X itself, its CDNs, and hosts that are not a chat site the post is introducing.
SKIP_HOSTS = {
    "x.com", "twitter.com", "mobile.twitter.com", "mobile.x.com", "t.co",
    "pic.twitter.com", "pic.x.com", "pbs.twimg.com", "video.twimg.com",
    "abs.twimg.com", "ton.twitter.com",
}
SKIP_SUFFIXES = (".twimg.com",)
# A youtube/news link next to a real site should not turn a single intro into multi.
DENY_HOSTS = {
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "threads.net",
    "facebook.com", "fb.com", "note.com", "wikipedia.org", "amazon.co.jp",
    "amazon.com", "google.com", "apple.com", "apps.apple.com", "play.google.com",
    "github.com", "giphy.com", "tenor.com", "line.me", "discord.com", "discord.gg",
}

# Always on. Japanese terms are substrings. Short Latin tokens use a boundary
# so "folklore" / "JCB" do not match. "07" is a birth-year token (2007), not
# a digit inside a longer number: "2007" and "107" do not match, "07" does.
_MINOR = [
    re.compile("炉"),
    re.compile("ロリ"),
    re.compile("制服"),
    re.compile("学校"),
    re.compile("高校"),
    re.compile("中学"),
    re.compile("小学"),
    re.compile("未成年"),
    re.compile(r"(?<![A-Za-z])JK(?![A-Za-z])", re.I),
    re.compile(r"(?<![A-Za-z])JC(?![A-Za-z])", re.I),
    re.compile(r"(?<![A-Za-z])loli", re.I),
    re.compile(r"(?<![A-Za-z])underage", re.I),
    re.compile(r"(?<![A-Za-z])child", re.I),
    re.compile(r"(?<!\d)07(?!\d)"),
]
_VOYEUR = [
    re.compile("逆さ"),
    re.compile("盗撮"),
    re.compile(r"(?<![A-Za-z])upskirt", re.I),
    re.compile(r"hidden[\s_\-]*cam", re.I),
]

# Strong topic words. Matching is substring after NFKC.
_TOPIC = (
    "ランダムチャット", "見せ合", "匿名チャット", "ひそひそ", "ランダム通話",
    "やりモク", "ヤリもく", "ヤリモク", "やりもく", "むっつり", "ランダムマッチ",
    "おなバト", "オナバト", "ビデオ通話", "1対1", "セットログ", "えちろぐ",
    "えちログ", "ランダムで",
)
_JP_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF\uFF66-\uFF9D\u4E00-\u9FFF\u3400-\u4DBF\u3005]")


def nfkc(text):
    return unicodedata.normalize("NFKC", text or "")


def clean_url(url):
    return (url or "").strip().rstrip(TRAIL_PUNCT)


def _host(url):
    raw = clean_url(url)
    if raw.lower().startswith("www."):
        raw = "https://" + raw
    if not re.match(r"https?://", raw, re.I):
        return ""
    try:
        host = urlparse(raw).hostname or ""
    except ValueError:
        return ""
    return host.lower()


def _skipped(host):
    if not host:
        return True
    bare = host[4:] if host.startswith("www.") else host
    if bare in SKIP_HOSTS or host in SKIP_HOSTS:
        return True
    if bare.endswith(SKIP_SUFFIXES) or host.endswith(SKIP_SUFFIXES):
        return True
    return False


def _denied(host):
    bare = host[4:] if host.startswith("www.") else host
    if bare in DENY_HOSTS or host in DENY_HOSTS:
        return True
    for suf in (".youtube.com", ".google.com", ".wikipedia.org", ".amazon.co.jp"):
        if bare.endswith(suf):
            return True
    return False


def parse_site(url):
    """Return (normalized https url, domain) or None if it is not an external site."""
    raw = clean_url(url)
    if raw.lower().startswith("www."):
        raw = "https://" + raw
    if not re.match(r"https?://", raw, re.I):
        return None
    try:
        parts = urlparse(raw)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if _skipped(host) or _denied(host):
        return None
    domain = host[4:] if host.startswith("www.") else host
    if not domain or "." not in domain:
        return None
    path = parts.path or ""
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    query = ("?" + parts.query) if parts.query else ""
    norm = "https://%s%s%s" % (domain, path if path != "/" else "", query)
    return norm, domain


def host_matches(host, patterns):
    host = (host or "").lower()
    if host.startswith("www."):
        host = host[4:]
    labels = host.split(".")
    for raw in patterns or []:
        p = str(raw).lower().strip()
        if not p:
            continue
        if p.startswith("*."):
            suf = p[2:]
            if host == suf or host.endswith("." + suf):
                return True
        elif p.endswith(".*"):
            pre = p[:-2]
            if pre and pre in labels[:-1]:
                return True
        elif host == p:
            return True
    return False


def _blank(text):
    text = " ".join((text or "").split())
    return text or None


def note_of(obj):
    if not isinstance(obj, dict):
        return {}
    note = obj.get("note_post") or obj.get("note_tweet") or {}
    return note if isinstance(note, dict) else {}


def quoted_posts(post):
    found = []
    if not isinstance(post, dict):
        return found
    for key in ("quoted_status", "quoted_post", "quoted_tweet"):
        q = post.get(key)
        if isinstance(q, dict):
            found.append(q)
    for q in post.get("_quoted") or []:
        if isinstance(q, dict):
            found.append(q)
    return found


def _entity_urls(obj):
    if not isinstance(obj, dict):
        return []
    out = []
    ents = obj.get("entities") or {}
    if isinstance(ents, dict):
        out.extend(ents.get("urls") or [])
    note = note_of(obj)
    ents = note.get("entities") or {}
    if isinstance(ents, dict):
        out.extend(ents.get("urls") or [])
    return [u for u in out if isinstance(u, dict)]


def _texts(obj):
    if not isinstance(obj, dict):
        return []
    out = []
    if isinstance(obj.get("text"), str):
        out.append(obj["text"])
    note = note_of(obj)
    if isinstance(note.get("text"), str):
        out.append(note["text"])
    return out


def _choose_entity_url(entity):
    """One site per link card. Prefer the expanded URL the post showed."""
    for key in ("expanded_url", "unwound_url"):
        raw = entity.get(key) or ""
        if isinstance(raw, str) and parse_site(raw):
            return raw
    return ""


def collect_sites(post):
    """Distinct external sites from the post, its note, and a quoted post.

    Order follows first appearance. x.com / t.co / Twitter image hosts are not
    sites. youtube and other big platforms are not sites either.
    """
    ordered = []
    by_url = {}

    def add(raw, entity):
        parsed = parse_site(raw)
        if not parsed:
            return
        norm, domain = parsed
        title = _blank(entity.get("title")) if isinstance(entity, dict) else None
        desc = _blank(entity.get("description")) if isinstance(entity, dict) else None
        if norm in by_url:
            cur = by_url[norm]
            if title and not cur.get("title"):
                cur["title"] = title
            if desc and not cur.get("description"):
                cur["description"] = desc
            return
        item = {"url": norm, "domain": domain, "label": None, "title": title, "description": desc}
        by_url[norm] = item
        ordered.append(item)

    def walk(obj):
        for entity in _entity_urls(obj):
            chosen = _choose_entity_url(entity)
            if chosen:
                add(chosen, entity)
        for text in _texts(obj):
            for m in URL_RE.finditer(text):
                add(m.group(0), None)

    walk(post)
    for quoted in quoted_posts(post):
        walk(quoted)
    return ordered[:30]


def _all_entities(post):
    ents = list(_entity_urls(post))
    for quoted in quoted_posts(post):
        ents.extend(_entity_urls(quoted))
    return ents


def display_text(post):
    """Full post text. The long note wins when X returns one. t.co is expanded."""
    if not isinstance(post, dict):
        return ""
    main = post.get("text") or ""
    note = note_of(post).get("text") or ""
    body = note if len(note) > len(main) else main
    for entity in _all_entities(post):
        short = entity.get("url") or ""
        exp = entity.get("expanded_url") or entity.get("unwound_url") or ""
        if isinstance(short, str) and isinstance(exp, str) and short and exp and short in body:
            body = body.replace(short, exp)
    return body.replace("\r\n", "\n").replace("\r", "\n")


def topic_blob(post, text):
    parts = [text or ""]
    for quoted in quoted_posts(post):
        parts.extend(_texts(quoted))
    return "\n".join(parts)


def topic_hit(text):
    t = nfkc(text)
    if any(k in t for k in _TOPIC):
        return True
    if "マッチング" in t and any(w in t for w in ("チャット", "ランダム", "匿名", "見せ")):
        return True
    if ("作っ" in t or "作って" in t or "作りました" in t) and any(w in t for w in ("チャット", "通話", "マッチ", "見せ")):
        return True
    return False


def on_topic(text, domains, cfg):
    if topic_hit(text):
        return True
    known = cfg.get("known_domains") or []
    platform = cfg.get("platform_domains") or []
    built = any(w in nfkc(text) for w in ("作っ", "作って", "作りました", "作った"))
    for domain in domains or []:
        if host_matches(domain, known):
            return True
        if built and host_matches(domain, platform):
            return True
    return False


def _line_at(text, idx):
    start = text.rfind("\n", 0, idx) + 1
    end = text.find("\n", idx)
    if end < 0:
        end = len(text)
    return text[start:end], start


def label_for(url, text):
    """【label】 or a short prefix on the line that contains this URL."""
    if not url or not text:
        return None
    variants = [url]
    if url.endswith("/"):
        variants.append(url[:-1])
    else:
        variants.append(url + "/")
    if url.startswith("https://"):
        rest = url[len("https://"):]
        variants.append("http://" + rest)
        variants.append("https://www." + rest)
        variants.append("http://www." + rest)
    idx = -1
    for v in variants:
        idx = text.find(v)
        if idx >= 0:
            break
    if idx < 0:
        return None
    line, start = _line_at(text, idx)
    m = LABEL_RE.search(line)
    if m:
        return m.group(1).strip() or None
    prev = text[:start].rstrip("\n")
    prev_line = prev.split("\n")[-1] if prev else ""
    if prev_line and "http" not in prev_line.lower():
        m = LABEL_RE.search(prev_line)
        if m:
            return m.group(1).strip() or None
    prefix = line[:idx - start]
    prefix = URL_RE.sub("", prefix)
    prefix = prefix.strip(" \t:：-—|｜↓↓・")
    prefix = re.sub(r"\s+", " ", prefix).strip()
    if prefix and len(prefix) <= 30 and "http" not in prefix.lower():
        return prefix
    return None


def apply_labels(sites, text):
    for site in sites:
        if not site.get("label"):
            site["label"] = label_for(site.get("url"), text)
    return sites


def kind_of(sites):
    n = len(sites or [])
    if n <= 0:
        return None
    if n == 1:
        return "single"
    return "multi"


def _for_match(text):
    return nfkc(URL_RE.sub(" ", text or ""))


def exclusion_reason(text, phrases=None, extra=""):
    """Return 'minor', 'voyeur', 'phrase', or None. URLs are ignored."""
    blob = _for_match(text) + "\n" + _for_match(extra)
    for p in _MINOR:
        if p.search(blob):
            return "minor"
    for p in _VOYEUR:
        if p.search(blob):
            return "voyeur"
    folded = blob.casefold()
    for phrase in phrases or []:
        if not phrase or not str(phrase).strip():
            continue
        needle = nfkc(str(phrase)).casefold()
        if needle and needle in folded:
            return "phrase"
    return None


def has_japanese(text):
    text = URL_RE.sub(" ", text or "")
    text = HASHTAG_RE.sub(" ", text)
    text = MENTION_RE.sub(" ", text)
    return _JP_RE.search(text) is not None


def is_foreign(text, cfg=None):
    if cfg is not None and not cfg.get("require_japanese", True):
        return False
    return not has_japanese(text)


def is_retweet(post):
    refs = []
    if isinstance(post, dict):
        refs = post.get("referenced_posts") or post.get("referenced_tweets") or []
    if any(isinstance(r, dict) and r.get("type") in ("retweeted", "reposted") for r in refs):
        return True
    return (post.get("text") or "").startswith("RT @") if isinstance(post, dict) else False


def clean_avatar(url):
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    host = (urlparse(url).hostname or "").lower()
    if host.endswith("twimg.com"):
        return url
    return None
