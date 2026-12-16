# RUNBOOK — チャットサイト紹介の収集（事前の知識が無いエージェント向け）

目的: `data/chatsite-feed.json`（ランダムチャット / 匿名の1対1 / マッチング / 見せ合い系のサイトを紹介している日本語の X 投稿）を更新し、GitHub へ push する。数時間に 1 回でよい。毎時でなくてよい。

X のデータは **`x` MCP の `CallDynamicTool` だけ** から取る。スクリプトは X を呼ばない。スクリプトが呼び出し計画を出し、あなたが実行し、スクリプトが結果をマージする。キー、トークン、パスワード、Cookie をリポジトリに置かない。紹介されているサイトの URL を開かない。ページもファイルも取得しない。OGP は X の応答に入っているものだけを使う。

予算はスクリプトに入っている（UTC の 1 日あたり最大 80 回、1 回の実行は最大 6 回、同時に出すのは最大 4 回、1 呼び出し 25 件まで）。アカウントの「今日の残り」が 300 未満の呼び出しは出さない。上書きしない。計画に従う。計画に無い id を、気を利かせて追加で取得しない。検索文を短く作り直さない。

標準エラーの次の行が、その回で使った X の呼び出し回数である。

```text
calls this run: N
```

回の途中にも同じ行が出る。その時点までの累計なので、終わりに出た行をその回の消費とする。

## Step 0: リポジトリが無いときだけ（`/workspace/chatsite-feed` が無い場合）

```bash
gh repo clone zeichi126-dot/chatsite-feed /workspace/chatsite-feed && cd /workspace/chatsite-feed \
 && git config user.name zeichi126-dot \
 && git config user.email 367127768+zeichi126-dot@users.noreply.github.com
```

（この環境の `gh` は `zeichi126-dot` でログインしている。状態はすべてリポジトリの中にあるので、取り直しても続きからになる。）

## Step 1: 回を始める（Shell を 1 回）

```bash
cd /workspace/chatsite-feed && git pull -q --rebase --autostash origin main; python3 bin/plan.py --new-run --publish-if-done
```

JSON が 1 行出る。`{"run_id", "round", "done", "next_step", "calls": [{"call_id","tool","arguments"}, ...]}`。`calls_this_run` は、その時点まで使った回数。`backfill` は、まだ取っていない既知の投稿 id の数。

- `"done": true` なら、スクリプトがすでに publish している。この回は終わり。理由が `account-reserve` のときは、今日の残りが 300 未満なので X を呼ばない。`budget` のときは、この収集の 1 日 80 回を使い切っている。どちらも次の実行まで待つ。
- `"calls"` が空で `"wait_seconds"` があるときは、分の上限で止まっている。**60 秒待って** `python3 bin/plan.py` を実行する。`--new-run` は付けない。

## Step 2: 並んだ X の呼び出しを、1 回の並列バッチで実行する

`calls` の **すべて** について、次を呼ぶ。

```text
CallDynamicTool(namespace="x", toolName=<tool>, arguments=<印字された arguments をそのまま>, write_to_file=true)
```

同じ並列バッチで全部出す。`arguments` は写すだけ（フィールド、id、クエリ、トークンを編集しない）。`ids` は配列のまま渡す。25 件を超えて足さない。検索を自分で追加しない。サイトの URL をブラウザや curl で開かない。

各呼び出しは `Result written to file: <path>` を返す。どの path がどの `call_id` かは覚えておく。結果が途中で切れて `Full text:` と書かれていても、スクリプトがたどる。あなたは返ってきた path を渡すだけでよい。

呼び出しがエラーやタイムアウトなら、その `call_id` は Step 3 に入れなくてよい。次の計画で出る。

## Step 3: 取り込み（Shell を 1 回）。次のラウンドの計画も出る

```bash
cd /workspace/chatsite-feed && python3 bin/ingest.py --publish-if-done C1=<path> C2=<path> ...
```

- 標準エラーに要約が 1 行出る（フィードの件数、今日使った回数、今日の残り）。その中の `calls this run: N` が、この回の消費。
- 標準出力は Step 1 と同じ形の、次の計画。
  - `"done": false` で `calls` がある: **Step 2** に戻る。call id はラウンドごとに C1 から振り直す。必ず最新の計画の id を使う。
  - `"done": false` で `calls` が空、`wait_seconds` がある: 60 秒待って `python3 bin/plan.py`（`--new-run` なし）。
  - `"done": true`: スクリプトがすでに `bin/publish.sh` を実行している（`generated_at` を更新し、検証し、commit し、push する）。**この回は終わり。**

`"done": true` まで Step 2 に戻る。呼び出しの形は変わらない。計画が呼び出しを出さないのに、自分の判断で検索しない。

最初の実行はバックフィル（既知の投稿 id を 25 件ずつ）だけで、検索は出ない。145 件なので、1 回の実行（最大 6 呼び出し）でキューが空になる。2 回目以降は、キーワードの OR 検索とドメインの OR 検索が、保存してある `since_id`（水位）から出る。水位より古い投稿は取りにいかない。

## うまくいかないとき

- 途中で止まった回の終わりには `bash bin/publish.sh` を単体で実行する。フィードの `generated_at` を更新し、検証し、`data` と `state` だけを push する。`index.html` の `<!-- MUSE-DATA:START -->` 〜 `END` のブロックと `muse.txt` / `muse.html` は作り直して一緒に push する（閲覧ページの見た目は変えない）。X は呼ばない。
- `python3 bin/validate.py` が仕様を調べる（問題があると終了コード 1）。
- 結果ファイルに「X reads left」の行が無いときは、ingest に `--reads-left=<分の残り>/<今日の残り>` を足してよい（任意）。
- `reads_left_minute` が 0 なら、計画は `wait_seconds: 60` を出す。60 秒待って `python3 bin/plan.py`（`--new-run` なし）。
- 直近の警告は `state/state.json` の `errors`。
- push が拒否された: `git pull --rebase origin main && git push origin HEAD:main`。
- 手動の CSV から id を足し直すときは `python3 bin/seed.py <csv>`。本文はコピーしない。X は呼ばない。

## スクリプトがすること（参照）

- `bin/plan.py`: 優先順に次だけを出す。(1) `state/backfill.json` の id を `get_posts_by_ids` で 25 件ずつ。残っているあいだは検索しない。(2) `search_posts_all`。クエリは `config.json` の `search_queries` をそのまま使う。`max_results` は 25、`sort_order` は `recency`。水位 `high_water` を `since_id` にする。水位が無いときだけ `start_time`（72 時間）。続きページは保存した `next_token` を 1 ページだけ。(3) リンクが展開されていない投稿の `get_posts_by_ids`。25 件たまるか、6 時間過ぎるまで待つ。(4) 48 時間以内の投稿の表示回数を、8 時間以上あいていて 3 回未満なら、25 件まで 1 回だけ数え直す。今日の残りが 300 未満、またはこの収集の 80 回を使い切っていたら、呼び出しは出さない。
- `bin/ingest.py`: 結果ファイルを読む（切れているときは `Full text:` の先を読む。ファイル内の JSON が複数でも、X の応答らしいものだけマージする）。予算と「X reads left」の行を数える。外部サイトが 1 つなら `single`、2 つ以上なら `multi`。ラベルと OGP の title / description をリンクに付ける。日本語が無い投稿、未成年・盗撮・`07`・高校の語句、話題が違う投稿は本文を残さない。普通のリポストは捨て、引用の URL は数える。`data/chatsite-feed.json` を全体書き直す。
- 状態: `state/state.json`（クエリと水位、予算、実行）、`state/posts.json`（フィード）、`state/seen.json`（処理した id と捨てた理由）、`state/backfill.json`（未取得の id）、`state/plan.json`（このラウンドの call_id）。

閲覧ページはリポジトリ直下の `index.html` です。`bin/publish.sh` は `data`、`state`、`status.json`、`muse.txt`、`muse.html`、`muse/`、それに `index.html` の MUSE-DATA ブロックを push します。閲覧ページの見た目（マークアップ、`styles.css`、`app.js`）は変えません。

- **リンク情報が欠けた検索結果の自動救済**: 検索結果の投稿に `entities`（リンク情報）が付いてこないことがあります。その投稿が日本語で、本文に t.co などのリンクらしい文字列がある場合、またはドメイン（`url:`）検索から来た場合は、本文が話題の語句に合うかどうかに関係なく `pending` に入ります。次の計画ラウンド（同じ回の中）で `get_posts_by_ids` により 25 件ずつ引き直し、その結果で外部サイトが無いと確かめられたときだけ `no-site` にします。引き直しでもリンク情報が欠けていたら、最大 3 回まで残します。呼び出しは既存の 1 回あたり・1 日あたりの上限の中で数えます。
- **JavaScript を動かさない読み手向けの出力**: `bin/muse.py`（`publish.sh` と、フィードを書き直すたびに実行）が、`index.html` の MUSE-DATA ブロック（上位 300 件、JS が動くと非表示）、`muse.txt`、`muse.html`（全件、JS なし）を作ります。`muse.txt` が約 300KB を超えたら `muse/part-N.txt` にも分けます。URL は `status.json` に載ります。`bin/validate.py` がこれらを検査します。

設定の意味と、読み取りを削っている理由は [README.md](README.md) にある。
