# duels.ink で AI に打たせる（MCP サーバー）

このリポジトリの AI（ES＝エメラルド/スティール、RS＝ルビー/サファイア、AE＝アンバー/エメラルド、
AR＝アンバー/ルビーの4デッキ。組み合わせは自由、ミラーも可）を、
PC の Claude から「道具（MCP ツール）」として呼べるようにしたもの。
Claude が Chrome で duels.ink の画面を読み、AI に手を聞き、画面で操作する。

```
duels.ink のタブ ──(extract.js が局面を読む)──> MCP サーバー（PC の Python）──> AI の手
        ↑                                                                   │
        └──────────── Claude in Chrome が画面で操作 <──── Claude ────────────┘
```

## ファイル

| ファイル | 役目 |
| --- | --- |
| `duels/convert.py` | duels.ink の局面 JSON → このリポジトリのエンジンの局面。AI の手 → duels.ink の操作 |
| `duels/advisor.py` | 局面を受け取り、マリガン／そのターンの手順／選択（誘発など）の答えを返す |
| `duels/mcp_server.py` | MCP サーバー本体（ツール `lorcana_advise` `lorcana_check` `lorcana_status`） |
| `duels/extract.js` | duels.ink のタブで実行する。局面を小さな JSON にする。ブリッジ（自動送信）も |
| `duels/helpers.js` | 画面を手で進めるときの補助（マリガン、選択パネル、誘発の連続、座標）。extract.js と一緒に配られる |
| `duels/samples_check.py` | 記録した局面で、エンジンの合法手と duels.ink の `availableActions` を照合 |
| `duels/fake.py` | duels.ink の代わり（エンジンの局面を duels.ink 形式にする。テスト用） |
| `checkpoints/current.txt` | 使う AI のファイル名（学習で新しい最強が出たら更新される） |

## 1. 準備（PC で1回だけ）

1. 最新のコードを取る。GitHub Desktop で `duels` ブランチを開き、
   「Branch」→「Update from main」（または `git pull origin main`）。
2. Python の部品を入れる（コマンドプロンプトで）:
   ```
   py -m pip install numpy mcp
   ```
   （`py` がなければ `python -m pip install numpy mcp`。Python 3.10 以上が必要）
3. 動作確認（AI が答えれば OK。数秒かかる）:
   ```
   cd <リポジトリの場所>
   py duels\mcp_server.py --test duels\samples\fake_turn.json
   ```
   `"kind": "turn"` と、`"say": "チャレンジ: …"` のような手順が出れば成功。

## 2. Claude に MCP サーバーを登録

**Claude Code（このリポジトリで作業している Claude）の場合**、リポジトリのフォルダで:
```
claude mcp add lorcana -- py duels/mcp_server.py
```
登録後、Claude Code を開き直す。`/mcp` で `lorcana` が connected になっていれば OK。

**別のフォルダ（プロジェクト）の Claude Code からも使う場合**は、`--scope user` で全プロジェクト共通に登録する
（どのフォルダで実行してもよい。サーバーのパスは絶対パスで書く。ログやモデルはサーバーの場所から探すので、作業フォルダはどこでもよい）:
```
claude mcp add --scope user lorcana -- py <リポジトリの場所>\duels\mcp_server.py
```

**Claude デスクトップアプリ（チャット）の場合**: 設定 → 開発者 → 「構成を編集」で
`claude_desktop_config.json` を開き、次を書いて保存し、アプリを再起動:
```json
{
  "mcpServers": {
    "lorcana": {
      "command": "py",
      "args": ["<リポジトリの場所>\\duels\\mcp_server.py"]
    }
  }
}
```

## 3. 対戦の流れ

1. duels.ink で Bot 戦を始める（4デッキのどれか同士。形式は Infinity）。
   デッキは見えた札から自動で判定する。相手がまだ1枚も見せていない間は ES↔RS、AE↔AR と仮定するので、
   相手のデッキが分かっていれば `lorcana_advise` の `opp_deck`（ES / RS / AE / AR）で教える（その試合の間は有効）。
2. ゲームのタブで次の1行を実行する（Claude in Chrome の JavaScript 実行）。MCP サーバーのブリッジが
   `duels/extract.js` と `duels/helpers.js` を配るので、ファイルの中身を送らなくてよい。試合ごとに実行し直してよい（前の分の見張りは止まる）。
   ```js
   fetch("http://127.0.0.1:8765/extract.js").then(r => r.text()).then(t => (0, eval)(t)).then(() => __lorcanaBridge())
   ```
   `"bridge on http://127.0.0.1:8765/state"` と返れば、次の3も済んでいる。
   この1行が動かないとき（ブリッジが立っていない、ページが eval を止める等）は、`duels/extract.js` の中身をまるごと実行して
   （`"lorcana extract ready"` と返る）、3へ。
   helpers.js の補助関数（マリガン、選択パネル、誘発の連続など）と画面の操作は `duels/logs/duels_ui_ops.md`。
3. 続けて `__lorcanaBridge()` を実行する。以後、局面が変わるたびに MCP サーバーへ自動で送られる。
   同時に**時間の見張り**も始まる（自分のターンが始まって 2分〈持ち時間のない対戦（持ち時間なしのプライベートテーブル）では 4分〉、
   または duels.ink の持ち時間の残りが 8秒を切ったら、ほかに何もしていなければターンを終了する。止めるなら `__lorcanaBridge(8765, {guard: false})`）。
   `lorcana_status` の `bridge_last_state` に gameId が出れば成功。
   出ない場合（ブラウザがローカル通信を止めた場合）は、毎回 `__lorcanaState()` の結果を
   `lorcana_advise` の `state` に渡す。
4. 以後のくり返し:
   - `lorcana_advise` を呼ぶ（ブリッジ使用時は引数なし）。
   - `kind` ごとに:
     - `mulligan`: `put_back` の札を1枚ずつクリック → 「カードN枚を入れ替える」（空なら「手札をキープ」）
     - `turn`: ページで `__lorcanaRun()` を実行する（引数なし: 今もらった助言をブリッジから取り、
       `steps` を上から `do_now` 個、つまり分岐の手前まで画面で続けて行う）。返り値の `stopped` を見る:
       - `null` … ターン終了まで済んだ
       - 「分岐…」「ここまで実行…」「選択待ち…」 … もう一度 `lorcana_advise` → `kind` に従う
       - 「できなかった: …」「画面が反応しない」 … `log` の最後の手を下の手順で手で行い、もう一度 `lorcana_advise`
       - 「時間切れ前にターン終了」 … 2分（または持ち時間）に近づいたので、残りを捨ててターンを終えた
       アクションの間に待ち時間は入れない（画面の反応を待つだけ）。
       対応している手: インク・プレイ（歌・シフト含む）・クエスト・チャレンジ・ロケーションへの移動・ターン終了。
       インクとプレイは手札からのドラッグ、クエスト・チャレンジ・移動は場のキャラのポップアップ（→ 対象をクリック）で行う。
       合唱・起動・別コスト・ID の無い札は止まるので手で行う。Bot 戦2局で確かめた結果は NOTES §13・§14。
       手で行う場合: `steps` を上から `do_now` 個だけ、画面で実行する（各 step の `how` に操作方法）。
       札は `cardInstanceId` で特定できる（手札 `[data-hand-card-id="…"]`、場 `[data-field-card-id="…"]`）。
       ID が null の札（`find_by_name` が付く）は、プランの途中で場や手札に入った札。名前で探す。
       同名の札が複数あるときは、名前に〔N枚目〕（duels.ink が並べる順）が付く。
       終わったらもう一度 `lorcana_advise`。最後の step が「ターン終了」なら、それで手番終わり。
     - `prompt`: `say` のとおりに答える。`answer` が resolve なら「解決」（はい／いいえなら「はい」側）、
       decline なら「断る」（「いいえ」側・「スキップ」）。`wait` なら誘発の処理中なので、数秒おいて局面を取り直し、もう一度 `lorcana_advise`。
       `manual` は AI が答えられない必須の選択: 自分で選び、何を選んだかをメモに書く。
       誘発パネルは「解決」で一番上から順に解決する。必須の誘発がいくつも並んだときは「すべて解決」でもよい。
       選択が積み重なったとき（`[select_trigger, boolean]` など）、AI は最後に出た選択に答える。
       `choose` があれば、その instanceId の札を選ぶ（対象・ロケーション・捨て札の札）。
       `choose_name` はデッキから札を選ぶとき（ID からは札が分からない）: 横に並んだ札（`[data-fanned-card-id]`）のうち
       `img.alt` がその英語名の札を `scrollIntoView` してクリック →「確定」。
       `choose_names` は候補の英語名の優先順（スクルージの財宝ハンター: 上から4枚のうちのアイテム）: 並んだ札のうち、
       このリストで一番前にある名前の札を選ぶ →「確定」。
       `number` は数を選ぶとき（ラプンツェルの取り除くダメージなど）: その数のボタン →「確定」。
     - `wait`: 相手の手番。数秒おいて、また `lorcana_advise`。
     - `error`: `say` を読む（カード一覧にも無いカード、など）。
   - 画面と `steps` が食い違ったら（札が見つからない等）、何もせずにもう一度 `lorcana_advise`。
5. 試合後: 勝敗と replayId を `duels/results.md` に1行追記。
   `duels/logs/<gameId>.jsonl`（局面と AI の答えの記録）と一緒に `duels` ブランチへ push。

## 注意

- AI が正確に知っているのは4デッキの 70 種類のカード。それ以外のカードは**代理カード**として扱う
  （サイトのカード一覧 `data/cards_db.json` のコスト・打点・意志力・ロア・キーワードだけを持ち、効果は計算に入れない）。
  答えに `proxy_cards`（代理カードの一覧）と警告が付く。効果の大きいカードには注意。
- 相手が4デッキ以外なら、見えたカードから環境のデッキ（`data/meta/` の中央値リスト）を当て、隠れた札をそのリストから配る。
  `opp_side` にデッキ名が出る。分かっていれば `opp_deck` にデッキ名の一部（例 "Steelsong"、"サファイア/スティール"）を渡せる。
- 効果を計算できない選択（代理カードの効果で自分のキャラを選ばされる等）は、その札が場から消えたと仮定して
  一番損の小さい候補を `choose` に出す（`guess: true`、推定）。
- カード一覧と環境のデッキは `python tools/meta_snapshot.py` で取り直せる（週に一度が目安）。
- 自分のデッキは `data/decklists/<ES|RS|AE|AR>.txt` をそのまま duels.ink の「デッキリストをインポート」に貼る
  （エンジンのリストと同じ。70枚すべて日本語Core で使える）。ランク戦（日本語BO1）は日本語Core 形式。
- 使うモデル: ES 対 RS は従来の ES/RS 専用モデル（`checkpoints/current.txt`）。それ以外の組み合わせは
  4デッキ共通モデル（`checkpoints/current4.txt`、無ければ 4デッキ学習ループの最良、それも無ければヒューリスティック）。
  `lorcana_status` の `model_four_decks` で確認できる。
- 4デッキの新しい札の未確認点（duels.ink で確かめたい）:
  - ロケーションの起動（スタートライン・カールの家）、合唱（`<合唱>`）、バンチ・オブ・バルーンの送信形式。画面の操作（`how`）で行う。
  - 「このターンもう使ったか」（ロケーション起動・グランドマザー・ウィロウの軽減）は、
    availableActions の `canActivate`（仮の名前）と「出せる／出せない」から逆算している。
  - ルールの仮定: レディ（決断力ある犬）は自分自身の登場でも +1、ウィロウの軽減はどのキャラを出しても消費、
    マイクの公開でキャラは必ず手札へ、
    野心と牙（Teeth and Ambitions）の2つ目の対象は相手キャラのみ（duels.ink では自分の別のキャラも選べ、相手のキャラが
    いなくても出せる。自分のキャラを傷つけるだけなので AI は出さない。`lorcana_check` にこの差が出ても無視してよい）、
    ミニーのターン1回は捨て札にロケーションがあるときだけ消費。
- 誘発の「〜してよい」のうち、エンジンが自動で決めているもの（Diablo の「引いてよい」など）は、
  `prompt` の答えもエンジンの決め方に合わせてある。
- アイテム起動・Belle と Scrooge の別コストは、duels.ink での送信形式が未確認。画面の操作（`how`）で行う。
- 持ち時間: ランク戦（日本語BO1）は standard 設定。開始 60秒、毎ターン +45秒（上限 120秒）、1アクションごとに +5秒。
  負けている状態で時間切れになる試合が続くとマッチングが一時停止される（サイトの表示より）。負けが決まったら投了する。
- 山札枚数の小さなずれ（4枚まで）は、見ている途中の札（Scrooge・Basil）や解決中のアクションの分なので無視してよい。
- `mismatch` が空でないときは、エンジンと duels.ink のルール判定が違う。
  `duels/logs` を push してもらえれば、こちらで直す。
