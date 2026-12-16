# chatsite-feed

X（旧Twitter）で **ランダムチャット / 匿名の1対1 / マッチング / 見せ合い系のサイトを紹介している日本語の投稿** を集め、1 つの JSON と閲覧ページに置きます。投稿そのもの（本文、著者、表示回数、貼ってあるサイト）を、表示回数の多い順に見られます。

**フィード**

https://raw.githubusercontent.com/zeichi126-dot/chatsite-feed/main/data/chatsite-feed.json

**画面**（GitHub Pages。`main` のルート）

https://zeichi126-dot.github.io/chatsite-feed/

`index.html` が同じ場所の `data/chatsite-feed.json` を読みます。更新スクリプトは `data` と `state` だけをコミットするので、閲覧ページは上書きしません。ログイン情報、トークン、Cookie は置いていません。スクリプトは X を呼ばず、紹介されているサイトも開きません。

## 何を残すか

本文・ノート・引用のどれかに日本語があり、外部サイトの URL が 1 つ以上あり、話題がチャット系か既知のドメインに当たる投稿です。普通のリポストは捨て、引用は残します。

- **single（1サイト）**: 外部サイトの URL がちょうど 1 つ。例: かわいいランダムチャットを作った、という投稿に `chat.am4.app` だけ。
- **multi（まとめ）**: 外部サイトの URL が 2 つ以上。例: 【本家】【MBTIマッチ】【やりモク専用】のように並べた投稿。

数える URL は `entities.urls` の `expanded_url`（無ければ `unwound_url`）、ノート、引用投稿です。`x.com` / `twitter.com` / `t.co` / 画像 CDN はサイトに数えません。1 枚のカードに expanded と unwound の両方があるときは 1 件です。YouTube などの大きなプラットフォームもサイトに数えません。

各リンクには、近くの行のラベル（【MBTIマッチ】など）、X が返した OGP の `title` と `description` を付けます。追加の呼び出しも、サイトへのアクセスもしません。

## フィードの中身

`data/chatsite-feed.json`（UTF-8）。毎回ファイル全体を書き直します。表示回数の多い順です。

- `generated_at`: 書き出した日時（日本時間 `+09:00`）
- `count`: `posts` の件数
- `posts`: 1 投稿につき 1 つ
  - `id`, `url`（`https://x.com/<ハンドル>/status/<id>`）
  - `handle`, `name`, `avatar`（`pbs.twimg.com` のときだけ。無いときは `null`）
  - `posted_at`（日本時間）, `lang`, `kind`（`single` または `multi`）
  - `impressions`, `likes`, `reposts`, `replies`, `quotes`, `bookmarks`, `counted_at`
  - `text`: 本文。ノートの方が長ければノート。t.co は展開先に戻してある
  - `sites`: `{url, domain, label, title, description}`。ラベルや OGP が無い項目は `null`
  - `gone`: 削除された投稿は `true`。7 日残してから消す

## 読み取りをどう節約しているか

X の上限は 1 分 30 回、1 日 1,000 回（UTC の 0 時に戻る）で、他のツールと共用です。この収集の上限は **1 日 80 回**、1 回の実行は **6 回**、同時に出すのは **4 回** です。1 呼び出しの結果は **25 件** を超えません。アカウントの「今日の残り」が **300 未満** の呼び出しは出しません。

初回は、手動で集めた投稿 id（`state/backfill.json`、145 件）を `get_posts_by_ids` で 25 件ずつ取ります。検索より安いです。キューが残っているあいだは検索しません。6 回で 145 件が埋まります（4 回 + 2 回）。

そのあとの検索は、広い OR を 1 呼び出しにまとめます。`since_id` は、そのクエリで見た最新 id（`high_water`）です。同じ投稿を読み直しません。水位が無い最初の 1 回だけ、過去 72 時間を `start_time` で見ます。25 件を超えた分の続きトークンは `backlog` に残し、次の実行で 1 ページだけ続けます。新しい投稿用の前進検索は、それと別に水位から出します。

表示回数の数え直しは、投稿から 48 時間以内、前回の計測から 8 時間以上、1 投稿あたり最大 3 回、1 回の計画で最大 25 件です。バックフィルが残っているあいだは出しません。

数時間に 1 回で足ります。毎時である必要はありません。止める判断は `plan.py` がします。

## 設定

条件は [`config.json`](config.json) です。更新スクリプトは `data` と `state` だけをコミットするので、設定を変えたら自分でコミットしてください。

| キー | 初期値 | 意味 |
| --- | --- | --- |
| `search_queries` | キーワード OR と、既知ドメインの `url:` OR | 検索文。`has:links -is:retweet`。言語では絞らない |
| `known_domains` | 手動収集のドメインと `*.workers.dev` など | 本文が短くても残すホスト。`*.` と `setlog.*` が使える |
| `platform_domains` | `*.github.io` など | これだけでは残さない。本文に「作った」があるときだけ |
| `require_japanese` | `true` | リンク・ハッシュタグ・メンションを除いた本文に日本語が無い投稿を除く |
| `sort_order` | `recency` | 検索の順。水位を使うので `recency` のままにする |
| `batch_size` / `max_results` | `25` | 1 呼び出しの上限。25 を超える値は 25 に切る |
| `bootstrap_lookback_hours` | `72` | 水位が無い最初の検索だけ |
| `refresh.max_age_hours` | `48` | これより古い投稿は数え直さない |
| `refresh.max_times` | `3` | 1 投稿を数え直す回数 |
| `refresh.min_interval_hours` | `8` | 数え直しの間隔 |
| `budget.daily_calls` | `80` | この収集が 1 日に使う上限 |
| `budget.max_calls_per_round` | `4` | 同時に出す数。8 が上限 |
| `budget.max_calls_per_run` | `6` | 1 回の実行の上限 |
| `budget.account_reserve` | `300` | 「今日の残り」がこれを下回る呼び出しはしない |

次の語はコードに固定してあり、設定では外せません。該当する投稿は本文を残さず、件数だけ `state/state.json` の `excluded_counts` に数えます。

- 未成年: 炉、ロリ、制服、学校、高校、中学、小学、未成年、JK、JC、loli、underage、child、単独の `07`（`2007` や `107` には反応しない）
- 盗撮: 逆さ、盗撮、upskirt、hidden cam

半角・全角は揃えてから見ます。URL の中の文字列では反応しません。

## ファイル

- `config.json`: 上の設定
- `bin/plan.py`: 次に出す X の呼び出しを JSON で 1 行出す。X は呼ばない
- `bin/ingest.py`: 結果ファイルを取り込んでフィードを書き、次の計画を出す
- `bin/publish.sh`: フィードを書き直し、検証し、変わっていれば commit して push する
- `bin/validate.py`: フィードが仕様どおりか調べる
- `bin/seed.py`: CSV の `post_url` から id だけをバックフィルに足す
- `data/chatsite-feed.json`: 公開するフィード
- `state/backfill.json`: まだ取っていない投稿 id
- `state/state.json`: 検索の水位、予算、実行中の回
- `state/posts.json`: フィードに載っている投稿
- `state/seen.json`: 一度処理した id。捨てた理由だけ残し、本文は残さない
- `state/plan.json`: 今のラウンドの呼び出し
- `index.html`, `app.js`, `styles.css`: 閲覧ページ

手順は [RUNBOOK.md](RUNBOOK.md) です。テストは `python3 -m unittest discover -s tests -v` です。
