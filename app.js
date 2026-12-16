/* Viewer for data/chatsite-feed.json. Site pages are not fetched; titles are already in the JSON. */
(function () {
  var SORTS = [
    { key: "impressions", label: "インプレッション" },
    { key: "posted_at", label: "投稿日時" },
    { key: "likes", label: "いいね" }
  ];
  var state = {
    posts: [],
    generatedAt: "",
    count: 0,
    sort: "impressions",
    dir: "desc",
    q: "",
    domain: "",
    kind: "all"
  };

  function el(tag, cls) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    return node;
  }

  function fmtNum(n) {
    var v = Number(n);
    return Number.isFinite(v) ? v.toLocaleString("ja-JP") : "—";
  }

  function fmtWhen(iso) {
    var m = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(iso || "");
    return m ? m[1] + " " + m[2] : (iso || "—");
  }

  function xHref(url) {
    return /^https:\/\/x\.com\/[A-Za-z0-9_]{1,15}\/status\/\d+$/.test(url || "") ? url : "";
  }

  function httpHref(url) {
    return /^https?:\/\/\S+$/i.test(url || "") ? url : "";
  }

  function siteDomain(site) {
    if (site && site.domain) return String(site.domain);
    try { return new URL(site.url).hostname.replace(/^www\./, ""); } catch (e) { return ""; }
  }

  function sitesOf(post) {
    return (post.sites || []).filter(function (s) { return s && typeof s.url === "string"; });
  }

  function matches(post) {
    if (state.kind === "single" && post.kind !== "single") return false;
    if (state.kind === "multi" && post.kind !== "multi") return false;
    var dom = state.domain.trim().toLowerCase();
    if (dom) {
      var hit = sitesOf(post).some(function (s) {
        return (siteDomain(s) + "\n" + (s.url || "")).toLowerCase().indexOf(dom) !== -1;
      });
      if (!hit) return false;
    }
    var q = state.q.trim().toLowerCase();
    if (!q) return true;
    var blob = [post.handle, post.name, post.text, post.id].join("\n");
    sitesOf(post).forEach(function (s) {
      blob += "\n" + [s.label, s.title, s.description, s.domain, s.url].join("\n");
    });
    return blob.toLowerCase().indexOf(q) !== -1;
  }

  function compare(a, b) {
    var dir = state.dir === "asc" ? 1 : -1;
    var c;
    if (state.sort === "posted_at") {
      var av = a.posted_at || "";
      var bv = b.posted_at || "";
      c = av < bv ? -1 : av > bv ? 1 : 0;
    } else {
      var an = Number(a[state.sort]);
      var bn = Number(b[state.sort]);
      if (!Number.isFinite(an)) an = -1;
      if (!Number.isFinite(bn)) bn = -1;
      c = an === bn ? 0 : an < bn ? -1 : 1;
    }
    if (c) return c * dir;
    return (a.id || "") < (b.id || "") ? 1 : -1;
  }

  function visible() {
    return state.posts.filter(matches).sort(compare);
  }

  function countKind(kind) {
    if (kind === "all") return state.posts.length;
    return state.posts.filter(function (p) { return p.kind === kind; }).length;
  }

  function meta() {
    var box = document.getElementById("meta");
    box.textContent = "";
    var when = el("span");
    when.append("更新 ");
    var b = el("b");
    b.textContent = state.generatedAt || "—";
    when.appendChild(b);
    var count = el("span");
    count.append("件数 ");
    var n = el("b");
    n.textContent = fmtNum(state.count);
    count.appendChild(n);
    var single = el("span");
    single.append("1サイト ");
    var s = el("b");
    s.textContent = fmtNum(countKind("single"));
    single.appendChild(s);
    var multi = el("span");
    multi.append("まとめ ");
    var m = el("b");
    m.textContent = fmtNum(countKind("multi"));
    multi.appendChild(m);
    box.append(when, count, single, multi);
  }

  function tabs() {
    var bar = document.getElementById("tabs");
    bar.textContent = "";
    [
      { id: "all", label: "すべて" },
      { id: "single", label: "1サイト" },
      { id: "multi", label: "まとめ" }
    ].forEach(function (item) {
      var button = el("button");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", state.kind === item.id ? "true" : "false");
      button.textContent = item.label + " " + fmtNum(countKind(item.id));
      button.addEventListener("click", function () {
        state.kind = item.id;
        render();
      });
      bar.appendChild(button);
    });
  }

  function sortbar() {
    var bar = document.getElementById("sortbar");
    bar.textContent = "";
    SORTS.forEach(function (item) {
      var button = el("button");
      button.type = "button";
      var arrow = state.sort === item.key ? (state.dir === "desc" ? " ▼" : " ▲") : "";
      button.textContent = item.label + arrow;
      button.className = state.sort === item.key ? "on" : "";
      button.setAttribute("aria-pressed", state.sort === item.key ? "true" : "false");
      button.addEventListener("click", function () {
        if (state.sort === item.key) state.dir = state.dir === "desc" ? "asc" : "desc";
        else {
          state.sort = item.key;
          state.dir = "desc";
        }
        render();
      });
      bar.appendChild(button);
    });
  }

  function domains() {
    var list = document.getElementById("domains");
    var seen = {};
    state.posts.forEach(function (post) {
      sitesOf(post).forEach(function (s) {
        if (siteDomain(s)) seen[siteDomain(s)] = true;
      });
    });
    list.textContent = "";
    Object.keys(seen).sort().forEach(function (d) {
      var opt = el("option");
      opt.value = d;
      list.appendChild(opt);
    });
  }

  function avatar(post) {
    var url = typeof post.avatar === "string" ? post.avatar : "";
    if (/^https:\/\/[^/]*twimg\.com\//.test(url)) {
      var img = el("img", "avatar");
      img.alt = "";
      img.referrerPolicy = "no-referrer";
      img.src = url;
      img.addEventListener("error", function () {
        var fallback = el("div", "avatar-fallback");
        fallback.textContent = (post.name || post.handle || "?").slice(0, 1);
        img.replaceWith(fallback);
      });
      return img;
    }
    var fallback = el("div", "avatar-fallback");
    fallback.textContent = (post.name || post.handle || "?").slice(0, 1);
    return fallback;
  }

  function card(post) {
    var art = el("article", "post");
    var head = el("div", "head");
    head.appendChild(avatar(post));
    var who = el("div", "who");
    var name = el("div", "name");
    name.textContent = post.name || "（名前なし）";
    var handle = el("div", "handle");
    handle.textContent = post.handle ? "@" + post.handle : "";
    var when = el("div", "when");
    when.textContent = fmtWhen(post.posted_at) + " JST";
    who.append(name, handle, when);
    var badges = el("div", "badges");
    var kind = el("span", "badge " + (post.kind === "multi" ? "multi" : "single"));
    kind.textContent = post.kind === "multi" ? "まとめ " + sitesOf(post).length + "件" : "1サイト";
    badges.appendChild(kind);
    if (post.gone) {
      var gone = el("span", "badge gone");
      gone.textContent = "削除";
      badges.appendChild(gone);
    }
    head.append(who, badges);

    var metrics = el("div", "metrics");
    [
      ["imp", "インプレッション", post.impressions],
      ["", "いいね", post.likes],
      ["", "リポスト", post.reposts],
      ["", "ブックマーク", post.bookmarks]
    ].forEach(function (row) {
      var span = el("span", row[0]);
      span.append(row[1] + " ");
      var b = el("b");
      b.textContent = fmtNum(row[2]);
      span.appendChild(b);
      metrics.appendChild(span);
    });

    var body = el("div", "body");
    body.textContent = post.text || "";

    var list = el("ul", "sites");
    sitesOf(post).forEach(function (site) {
      var li = el("li", "site");
      if (site.label) {
        var label = el("div", "label");
        label.textContent = "【" + site.label + "】";
        li.appendChild(label);
      }
      if (site.title) {
        var title = el("div", "title");
        title.textContent = site.title;
        li.appendChild(title);
      }
      if (site.description) {
        var desc = el("div", "desc");
        desc.textContent = site.description;
        li.appendChild(desc);
      }
      var line = el("div", "url");
      var href = httpHref(site.url);
      if (href) {
        var a = el("a");
        a.href = href;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = site.url;
        line.appendChild(a);
      } else {
        line.textContent = site.url || "";
      }
      if (siteDomain(site)) {
        var dom = el("button", "dombtn");
        dom.type = "button";
        dom.textContent = siteDomain(site);
        dom.style.marginLeft = "8px";
        dom.addEventListener("click", function () {
          state.domain = siteDomain(site);
          document.getElementById("domain").value = siteDomain(site);
          render();
        });
        line.appendChild(dom);
      }
      li.appendChild(line);
      list.appendChild(li);
    });

    var actions = el("div", "actions");
    var href = xHref(post.url);
    if (href) {
      var open = el("a", "x");
      open.href = href;
      open.target = "_blank";
      open.rel = "noopener noreferrer";
      open.textContent = "投稿を開く";
      actions.appendChild(open);
    }
    var copy = el("button");
    copy.type = "button";
    copy.textContent = "本文をコピー";
    copy.addEventListener("click", function () {
      var done = function () {
        copy.textContent = "コピーしました";
        setTimeout(function () { copy.textContent = "本文をコピー"; }, 1200);
      };
      var text = post.text || "";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, done);
      } else {
        done();
      }
    });
    actions.appendChild(copy);

    art.append(head, metrics, body, list, actions);
    return art;
  }

  function render() {
    meta();
    tabs();
    sortbar();
    var rows = visible();
    var shown = document.getElementById("shown");
    shown.textContent = "表示 " + fmtNum(rows.length) + " 件";
    var out = document.getElementById("out");
    out.textContent = "";
    if (!rows.length) {
      var empty = el("div", "empty");
      var h = el("h2");
      h.textContent = state.posts.length ? "条件に合う投稿がありません" : "まだ投稿がありません";
      var p = el("p");
      p.textContent = state.posts.length ? "検索かドメインの条件を外してください。" : "収集が始まると、ここに投稿が並びます。";
      empty.append(h, p);
      out.appendChild(empty);
      return;
    }
    rows.forEach(function (post) { out.appendChild(card(post)); });
  }

  function fail(message) {
    var out = document.getElementById("out");
    out.textContent = "";
    var box = el("div", "error");
    var h = el("h2");
    h.textContent = "読み込めませんでした";
    var p = el("p");
    p.textContent = message;
    box.append(h, p);
    out.appendChild(box);
    document.getElementById("meta").textContent = "読み込みに失敗しました";
  }

  document.getElementById("q").addEventListener("input", function (ev) {
    state.q = ev.target.value || "";
    render();
  });
  document.getElementById("domain").addEventListener("input", function (ev) {
    state.domain = ev.target.value || "";
    render();
  });
  document.getElementById("top").addEventListener("click", function () {
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  window.addEventListener("scroll", function () {
    document.getElementById("top").style.display = window.scrollY > 600 ? "grid" : "";
  }, { passive: true });

  fetch("./data/chatsite-feed.json", { cache: "no-store" })
    .then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    })
    .then(function (data) {
      state.posts = Array.isArray(data.posts) ? data.posts : [];
      state.generatedAt = data.generated_at || "";
      state.count = typeof data.count === "number" ? data.count : state.posts.length;
      domains();
      render();
    })
    .catch(function (e) {
      fail(e && e.message ? e.message : "不明なエラー");
    });
})();
