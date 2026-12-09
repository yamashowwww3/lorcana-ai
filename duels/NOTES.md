# duels.ink の画面・局面・操作の調査メモ

2026-12-08 に、Chrome（Claude in Chrome）から duels.ink の Bot 戦を実際に操作して調べた内容。
対象ゲーム: 練習戦（Bot Normal、自分 = es〈エメラルド/スティール〉、相手 = Amber/Sapphire Meta、形式 Infinity）。

公式のドキュメントはないので、すべて画面・通信・JS バンドルの観察から。サイトの更新で変わりうる。

---

## 1. 対戦の始め方（Bot 戦）

1. トップページ下の「練習 — AIボットを相手にデッキを試せます — **ボットと対戦**」。
   押すとすぐ練習用テーブルが作られ、`/table/<tableId>` に移る。
2. 難易度: イージー（約930 MMR）/ ノーマル（約1,370）/ ハード（約1,520）。
3. 自分のデッキを選ぶ。Bot のデッキは既定で「ランダムデッキ」（開始時に決まる。今回は `bot-meta-core-amber-sapphire`）。
4. 練習オプション: 先攻（コイントス / 自分から / ボットから）、「ボットの手札を見る」、「ボットのインクを表示」。
5. 「ゲームを開始」→ `/game/<gameId>` に移る。コイントスに勝つと先攻/後攻を選ぶ。

**注意: 形式が Core のままだと、Core で使えないカードを含むデッキは開始できない。**
デッキ選択欄に「N cards are not legal in Core Constructed format」と出ていると、
「ゲームを開始」が `POST /api/table/<tableId>/action` → 400 で失敗し、「ゲームを開始できませんでした」と表示される。
右上の「Core / 編集」→「ゲームフォーマット」を **Infinity**（または No Limit）にすると始められる。

練習戦は戦績やボットの学習に含まれない（設定画面の注記）。

---

## 2. 画面の構成

画面は canvas ではなく普通の DOM（React）。上半分が相手、下半分が自分。

| 場所 | 中身 | DOM の目印 |
| --- | --- | --- |
| 最上段 | 相手の手札（裏向き。手札公開中は表向き） | `[data-player-hand="2"]`、各札 `[data-opponent-hand-card-index]` |
| 左上の数字 | 相手のロア | |
| 2段目 | 相手のインク置き場。中央の「0/2」は 使えるインク/総インク | `[data-ink-zone="2"]` |
| 3段目 | 相手の場 | `[data-opponent-field]` |
| 4段目 | 自分の場 | `[data-drop-zone="field"]` |
| 5段目 | 自分のインク置き場。左端に点線の「Drop / Ink」枠 | `[data-drop-zone="ink"][data-ink-zone="1"]` |
| 最下段 | 自分の手札 | `[data-player-hand="1"]`、各札 `[data-hand-card-id="<instanceId>"]` |
| 右下 | 「取り消す」「ターンを終了」、デッキ残り枚数 | |
| 左サイドバー | プレイヤー、「ボットの手札を見る」「ボット戦を終了」、ゲームログ（日本語） | |

場のカードは `[data-field-card-id="<instanceId>"]`。ほかに `data-card-damage`、`data-singer-id`、`data-challenge-attacker-id` などの属性がある。
出したばかりのキャラには「塗りたて」（乾いていない）の札が付く。
アクセシビリティ名が付いているのはマリガン画面の札（"Select Diablo for mulligan"）やボタン類で、盤面の札には付いていない。

---

## 3. 操作方法（画面）

| やりたいこと | 操作 |
| --- | --- |
| マリガン | 戻す札をクリック（"Deselect…" に変わる）→「カードN枚を入れ替える」。そのままなら「手札をキープ」 |
| インクにする | 手札の札を、インク置き場左端の点線枠（`[data-ink-placeholder]`、「Ink」/「Drop」と表示）へ**ドラッグ**。クリック選択→枠クリックでも入るが、選択が外れて効かないことが多い |
| カードをプレイ | 手札の札を**自分の場へドラッグ**。クリック選択→場をクリックはうまく効かないことがあった |
| 歌う | 歌を手札から、光っている（歌える）キャラの上へ**ドラッグ**。送信は `PLAY_CARD` に `singerInstanceIds` が付く。歌を場へドロップするとインクで払う |
| シフト | シフト先（場の同名キャラ）の上へ手札の札を**ドラッグ**。確認ダイアログは出ずにそのままシフトする。空いた場所へドロップすると通常プレイ（通常コスト） |
| クエスト | 場の自分のキャラに**マウスを乗せる** → カード詳細のポップアップが出る → 中の「[Q] クエスト」をクリック |
| チャレンジ | 同じポップアップの「[C] チャレンジ」→「対象を1つ選ぶ」状態になる → 相手のエグザートしたキャラをクリック |
| 対象を選ぶ（`select_target`） | 光っている候補のカードをクリック。候補は `pendingPrompts[0].validTargets` |
| 誘発能力の解決 | 右側に「誘発能力の解決」パネルが出る →「解決」。任意の能力なら「断る」で使わない |
| ターン終了 | 右下「ターンを終了」→ 確認ダイアログの「ターンを終了」。ダイアログには「スペースキーですぐ終了できる」とあるが、今回は Space キーでは終わらなかった |

ポップアップは、カード上のホバーで開く（Radix の popover、`[data-radix-popper-content-wrapper]`）。
操作できる行（クエスト/チャレンジ）だけが `cursor-pointer` 付きで強調表示される。行は `div.group/action` で、JS から `.click()` しても動く。

そのほか:

- 相手の手番中でも、自分のカードの誘発（例: Diablo - Devoted Herald の「相手がドローしたら引いてよい」）で `pendingPrompts` が出る。答えるまで相手の手番が進まない
- 歌を使うと、右上に YouTube の小さなプレイヤーが出て曲が流れることがある（カードの演出機能）
- 試合が終わると「勝利/敗北」の画面になり、「ゲームログを見る」「リプレイを見る」「再戦」「デッキを交換して再戦」「ホームに戻る」が並ぶ。
  「デッキを交換して再戦」は**Bot とデッキを入れ替えて**すぐ次の試合を始める（設定画面は出ない）
- マリガンで戻す札を JS からまとめて `.click()` すると最後の1枚しか選ばれない。1枚ずつ間を空けて押す
- ブラウザの表示領域の高さが変わると、手札や場の座標もずれる。座標は毎回 DOM から取り直す

---

## 4. 局面データの取り方

### 4-1. 画面の React プロパティから（いちばん楽）

盤面コンポーネントの props に、プレイヤー視点の局面がまるごと入っている。手札の DOM から React fiber を 16 段たどった先。

```js
const el = document.querySelector('[data-hand-card-id]');
const fk = Object.keys(el).find(k => k.startsWith('__reactFiber'));
let f = el[fk]; for (let i = 0; i < 16; i++) f = f.return;
const game = f.memoizedProps.game;   // ← 局面
```

この `game` では、カードにカード定義（名前・コスト・能力テキストなど）が展開済み。
段数はサイトの更新で変わるので、`memoizedProps.game` を持つ祖先を探す形にしておくほうが安全。

### 4-2. WebSocket から（確実）

- 接続先: `wss://ws8.duels.ink/game/<gameId>`（`ws8` はシャード番号。トークンは `GET /api/game/<gameId>/ws-token`）
- 別に `wss://…/presence`（フレンドのオンライン状態など）もある
- メッセージはすべて JSON テキスト

受信する主な型:

| type | 中身 |
| --- | --- |
| `game_update` | `{game, message, takenAction?}`。**行動のたびに局面全体を送ってくる**（約4〜5KB）。`takenAction` に直前の行動の詳細（相手の行動も含む） |
| `game_log` | `{logs:[…], fromIndex, isGameFinished}`。ログ1件は `{id, timestamp, turnNumber, player, type, message, cardRefs, data}` |
| `action_result` | `{success, requestId}`（自分が送った行動の結果） |
| `heartbeat` | `{timestamp, stateVersion, buildId}` |
| `ping` / `pong` | 生存確認 |

ページに後から仕掛ける場合は、`WebSocket.prototype.send` と `MessageEvent.prototype.data` の getter を差し替えると、既存の接続の送受信も拾える（今回の調査で使った方法）。

### 4-3. `game` の中身

```
id, stateVersion, status("mulligan"|"playing"|…), currentPlayer(1|2), viewingAs, firstPlayer,
turnNumber, hasInkedThisTurn, winner, turnGateState,
myPlayer:  { hand[], field[], items[], inkwell[], discard[], lore, inkDrops, deckCount }
opponent:  { handCount, deckCount, field[], items[], inkwell[], discard[], lore, inkDrops,
             revealedHand?, revealSource?, revealKey? }   ← 手札公開効果の後だけ revealedHand が付く
opponents: [ {…opponent と同じ, seat, name} ]             ← 多人数卓用
pendingPrompts[]                     ← 自分が答えるべき選択（下記）
availableActions                     ← 今できる行動（下記）
mulliganState { currentMulliganPlayer, myDone, opponentDone, canSubmit }
isBotGame, botGameConfig { difficulty:"v2", deckId }, replayId, playerNames, canRequestUndo, allowFreeUndo …
```

WebSocket 上のカード（インスタンス）:

```json
{"definitionId":"4-71","instanceId":"01a255cf-…","damage":0,"exerted":false,"justPlayed":false,
 "appliedEffects":[],"cardsUnder":[]}
```

- `definitionId` は「セット番号-カード番号」（英語版の番号）。`4-71` = Diablo - Maleficent's Spy
- `justPlayed: true` = 塗りたて（このターンに出た）
- インク置き場は `{hidden:true, exerted}`。公開されたカードは `{hidden:false, card:{…}}`
- React 側（4-1）のカードには `fullName, cost, inkable, strength, willpower, lore, colors, rulesText, imageUrl …` も入る

`availableActions`（ルール判定をサーバーがやってくれている）:

```json
{"canInk":true,"canEndTurn":true,"availableInk":2,"remainingInkActions":1,
 "cards":{
   "<手札の instanceId>": {"canInk":true,"canPlay":false,"playBlockedReason":"Need 3 ink",
                           "canSing":false,"validSingers":[],"singerCosts":{}},
   "<場の instanceId>":   {"canQuest":true,"effectiveLore":1,"canChallenge":false,
                           "challengeBlockedReason":"No valid targets","canBeSinger":true}
 }}
```

場のキャラには、チャレンジの結果の予測まで入っている:

```json
{"canQuest":true,"effectiveLore":1,"canChallenge":true,"effectiveStrength":4,
 "validChallengeTargets":["<相手の instanceId>"],
 "challengeTargetInfo":[{"instanceId":"…","damageToTarget":4,"willBanishTarget":true,
   "damageToAttacker":3,"willBanishAttacker":true,"hasEvasive":false,"hasWard":false,"hasBodyguard":false}]}
```

プレイ制限は `availableActions.activePlayRestrictions` に入る
（例: 相手の Pete - Games Referee →
`{"blockedTypes":["action"],"expiresAt":"start_of_next_turn","sourceAbilityName":"BLOW THE WHISTLE"}`）。

`pendingPrompts` の例（Diablo の誘発）:

```json
{"id":"…","player":1,"type":"select_trigger","message":"chooseTriggerOrder","required":true,
 "triggers":[{"id":"…","sourceCardInstanceId":"…","sourceCardId":"4-71",
              "sourceCardName":"Diablo - Maleficent's Spy","abilityName":"SCOUT AHEAD",
              "optional":true,"status":"pending"}]}
```

バンドル中にある選択の型: `select_trigger, select_target, select_card, select_numeric, select_amounts,
distribute_amounts, select_player(s), select_modal, reveal_until, look_at_select, look_reveal_select,
look_select_multi_type, scry_choice, order_cards, reveal_compare_conditional_play, name`。

### 4-4. ターン番号の数え方

- データ（`turnNumber`・ログ）は**両者で1ずつ**: 先攻1ターン目も後攻1ターン目も `turnNumber=1`
- 画面左のログは**通算**: 「ターン3」= 先攻の2回目のターン

---

## 5. 行動の送信形式

クライアントは WebSocket に次の形で送る。

```json
{"type":"action","action":{…},"requestId":"<uuid>","gameId":"<gameId>"}
```

実際に観察した `action`:

| 操作 | action |
| --- | --- |
| マリガン | `{"type":"MULLIGAN","selectedCardIds":["<instanceId>",…]}`（キープは空配列のはず） |
| インク | `{"type":"ADD_TO_INK","cardInstanceId":"…"}` |
| プレイ | `{"type":"PLAY_CARD","cardInstanceId":"…"}` |
| 誘発の解決 | `{"type":"RESPOND_TO_PROMPT","response":{"promptId":"…","type":"select_trigger","triggerId":"…"}}` |
| クエスト | `{"type":"QUEST","cardInstanceId":"…"}` |
| チャレンジ | `{"type":"ATTACK","attackerInstanceId":"…","targetInstanceId":"…"}` |
| シフト | `{"type":"PLAY_CARD","cardInstanceId":"<手札の札>","shiftTargetInstanceId":"<場のシフト先>"}`（3戦目で確認） |
| ターン終了 | `{"type":"END_TURN","inputSource":"confirm-dialog","expectedTurnNumber":1,"expectedCurrentPlayer":1}` |

バンドルから読めた、ほかの行動:

- `PLAY_CARD` の追加項目: `singerInstanceIds`（歌う）、`shiftTargetInstanceId(s)` / `shiftOptionId`（シフト）、
  `discardedCardIds`、`alternativePlayCost`、`fromUnderItemInstanceId`、`declineFreePlay`
- `QUEST` に `skipNonMandatoryTriggers`
- `BOOST`、`ACTIVATE_ABILITY {cardInstanceId, abilityName, targetCharacterInstanceId?}`、
  `MOVE_TO_LOCATION {characterInstanceId, locationInstanceId}`
- `CONCEDE`、`ABANDON_BOT_GAME`、`REVEAL_BOT_HAND`、`REQUEST_UNDO` / `RESPOND_TO_UNDO` / `CANCEL_UNDO`、
  `CANCEL_ABILITY`、`REWIND_ABILITY_CHOICE`、`CHOOSE_STARTING_PLAYER {choice}`、`COIN_TOSS_COMPLETE`

`engine.py` の `legal_actions()` との対応:

| engine.py | duels.ink |
| --- | --- |
| `("ink", key)` | `ADD_TO_INK`（duels はカード個体 = instanceId で指定） |
| play 系 | `PLAY_CARD`（歌・シフトは追加項目） |
| `("quest", uid)` | `QUEST` |
| `("challenge", uid, t)` | `ATTACK` |
| `("move", uid, loc)` | `MOVE_TO_LOCATION` |
| activate 系 | `ACTIVATE_ABILITY` |
| `("end",)` | `END_TURN` |
| pending の選択 | `RESPOND_TO_PROMPT` |

---

## 6. カード ID の対応

- duels.ink の `definitionId` = `"<セット>-<カード番号>"`（英語版の番号）
- このリポジトリの `data/*.json` は `sets_order`（例 400 = 第4弾）と `collector_number`（例 71）を持つので、
  `f"{sets_order//100}-{collector_number}"` で引ける場合が多い（Diablo は `4-71` で一致）
- **ただし日本語版はセットによって番号が英語版とずれる**（第3弾は日本語版226枚・英語版204枚）。
  確実にするには、`card_file`（例 `071_DLCS3_…_KitCloudkicker_ToughGuy_JA`）の英語名で突き合わせる
  （同じやり方の実装が `meeting-bot\lorcana-sim\study\cardmap.py` にある）

---

## 7. 試合後のデータ

- `game.replayId` のリプレイは、`GET https://duels.ink/api/replay/<replayId>`（トークン不要、gzip の JSON）で取れる。
  **対戦中は 404**。試合が終わった直後から取れた（今回の Bot 戦: 51KB、ログ239件、`winner:2`、`victoryReason:"lore"`、`turnCount:10`）
- リプレイ JSON の項目: `format, gameId, perspective, createdAt, playerNames, winner, victoryReason, turnCount,
  baseSnapshot, frames, logs, baseSnapshotLogCount, decklist, fromPlayground, playerCinematics`
- リプレイ JSON の `logs` には `INITIAL_HAND` / `MULLIGAN` / `CARD_PLAYED` / `CARD_INKED` / `CARD_QUEST` / `CARD_ATTACK` /
  `CARD_DESTROYED` などが入る（以前の調査。`C:\Users\astra\duels-analytics\` のメモ参照）
- 自分の全対戦履歴は `GET /api/me/match-history?format=json`（API トークン要。20リクエスト/分の制限）

---

## 8. 未確認・注意

- ロケーションへの移動、起動能力は画面では未操作
- シフトは3戦目（gameId `01a255fd-6f7c-732a-b781-2e398c30d557`、Amber/Sapphire 側）で確認した。
  手札の札の `availableActions` に `canShift` / `shiftCost` / `validShiftTargets`（場の instanceId の配列）が出る。
  通常コストに足りなくても `canPlay:false, playBlockedReason:"Need 6 ink"` のまま `canShift:true` になる。
  シフト先が乾いていれば、シフトしたキャラはその手番にクエストできる。ログは「〜に〜を変身させる（変身4）」。
  シフトしたキャラが退場すると、下にあった札も捨て札に行く
- 1戦目でこちらの Diablo - Devoted Herald は通常プレイ（コスト3）だった。シフトしたのは Bot 側
  （Daisy Duck - Paranormal Investigator を Ghost Finder に、リプレイの `CARD_PLAYED` が `usedShift:true, shiftCost:4`）
- 「再戦」は直前の試合のデッキ割り当てを引き継ぐ。「デッキを交換して再戦」のあとに「再戦」すると入れ替えたまま。
  自分のデッキに戻すには「ボット戦を終了」→ ホームの「ボットと対戦」から選び直す
- Judy Hopps - Lead Detective（自分の手番中、探偵に Resist +2）がいると、`challengeTargetInfo` の
  `damageToAttacker` / `attackerResistReduction` に反映される
- 4戦目（gameId `01a25606-d254-71f5-8b7b-9b4a5c619a0d`、replayId `01a25606-d256-7bee-9ed0-d7b193ce19d8`）は
  es で打ち、7–21 で負けた。Bot のデッキは `bot-meta-ja-pawpsicles-aggro`（Lilo - Bundled Up ×2、Alice - Savvy Sailor、
  Splatter Phoenix、Pete、Calhoun、Pawpsicle）。「ランダムデッキ」は毎回違うデッキになる
- Malicious, Mean, and Scary（相手キャラ全員にダメージ・カウンター1つ）は、Lilo - Bundled Up の
  「相手のターン中、最初にダメージを受けるとき受けない」で防がれた（このエンジンではカウンターを置くのもダメージ扱い）。
  そのかわり盾は消費されるので、続けて Let the Storm Rage On を撃てば落とせた
- 手札が減ると手札の座標が変わり、直前にホバーしていた札が持ち上がったままだとドラッグが空振りする。
  ドラッグの前にマウスを遠くへ動かしてから `__hand()` で座標を取り直す
- ポップアップがほかのカードの上に開いたままだと、隣のカードにホバーしても前のカードのポップアップが残る。
  一度遠くへマウスを動かして閉じてからホバーし直す
- Space キーでのターン終了は効かなかった（設定が必要かもしれない）
- 調べた対戦（gameId `01a255cf-9b8d-79e5-9d07-17eede10bbeb`、replayId `01a255cf-9b90-7d6e-999a-ece622390938`）は
  最後まで打って 5–20 で負けた（ノーマル Bot、相手は Amber/Sapphire の探偵デッキ）
- 2戦目（gameId `01a255e1-8972-7fca-ade3-14ba90f83cd3`）はデッキを入れ替えて Amber/Sapphire 側で打ち、6–21 で負けた。
  Bot が Pete - Games Referee / Toulouse を続けて出し、こちらのアクション（Raging Storm など）を毎ターン封じてきた。
  Raging Storm を2枚抱えたままインクが7で止まった
- 相手の Daisy Duck - Paranormal Investigator がエグザートしている間は、こちらがインクに置いたカードもエグザート状態で入る
  （`availableInk` が増えない）。インクを置く判断に効く
- WebSocket に自前で行動を送るような自動操作は、サイトの利用規約を確認してから。
  少なくともランク戦・他人との対戦ではやらない

---

## 9. MCP（duels/MCP.md）での実行記録（2026-12-09）

### 準備

- `duels` に main を取り込んだ（マージコミット 57ddca7）
- MCP サーバー `lorcana` を Claude Code のユーザー設定（`~/.claude.json` の `mcpServers`）に登録した:
  `py C:/Users/astra/src/lorcana-ai/duels/mcp_server.py`。`claude` コマンドが PATH に無かったので手で書いた。
  読み込まれるのは Claude Code を開き直してから。今回のセッションでは同じ関数（`mcp_server.advise/check`）を
  小さなローカル HTTP サーバー経由で呼んで代用した（中身は同じ。ブリッジも 8765 で同じものを起動）
- duels.ink のアカウント D4C に、エンジンの `DECKS` から（英語名で）デッキ「ES」（60枚）と「RS」（61枚）を作った（非公開）。
  デッキ画面の「Import」で、テキスト欄に1枚ずつ打つとタブが固まったので、値を JS で一度に入れて input イベントを出した
- Bot のデッキ選択は形式で絞られる。先に形式を Infinity にしてから「あなたのデッキ」の RS を選ぶ。
  このとき `botGameConfig` に `mirrorCardIds` が入る
- https のページから `http://127.0.0.1` への通信は Chrome の「ローカル ネットワークへのアクセス」の許可が要る
  （初回に許可ダイアログ。許可するまで fetch が pending のまま）

### 1) game_update の記録 → `duels/samples/game1.jsonl`

- 自分 ES（手で打った）、Bot RS（ノーマル、Infinity）。10–20 で負け。
  gameId `01a25628-994a-71cb-bfcd-fa220e602a26`、replayId `01a25628-994e-7a94-8880-338ab7558b39`
- WebSocket のコンストラクタを包んで、`game_update` を含むメッセージを 124 件記録した（約 1 MB）

### 2) samples_check

`py duels\samples_check.py duels\samples\game1.jsonl`（1回目、`duels/idmap.json` が無い状態）:
```
124 states, 9 in my main phase, 2 with differences
    97  unsupported card: unknown definitionId 3-91 (no name given)
     1  RS: deck 49 by the list, 45 on duels.ink
     1  RS: deck 48 by the list, 45 on duels.ink
game fields: ['activeChallenge', 'allowFreeUndo', 'animationQueue', 'availableActions', 'botGameConfig', 'canCancelInProgressAbility', 'canInitRematch', 'canRequestUndo', 'canRewindAbilityChoice', 'canUndoChoice', 'choiceUndoAbilityName', 'choiceUndoIsLastStep', 'currentPlayer', 'firstPlayer', 'gameEndedAt', 'gameStartedAt', 'hasInkedThisTurn', 'id', 'isBotGame', 'isMatchmaking', 'mulliganInks', 'mulliganState', 'myPlayer', 'nextUndoHasRevealedInfo', 'opponent', 'opponentHasPendingPrompts', 'opponentPlayRestrictions', 'opponentPromptSources', 'opponents', 'pendingPrompts', 'playerCinematicsData', 'playerNames', 'playerUserIds', 'preferences', 'promptSourceCard', 'rematchEnabled', 'replayId', 'stateVersion', 'status', 'triggerBagView', 'turnGateState', 'turnNumber', 'undoDeclineLimitReached', 'victoryReason', 'viewingAs', 'waitingForOpponent', 'winner']
player fields: ['deckCount', 'discard', 'field', 'hand', 'handCount', 'inkDrops', 'inkwell', 'items', 'lore', 'revealKey', 'revealSource', 'revealedCardsThisTurn', 'revealedHand']
card fields: ['abilityCounters', 'appliedEffects', 'cardsUnder', 'damage', 'definitionId', 'exerted', 'hasQuestedThisTurn', 'instanceId', 'justPlayed']
```

`3-91` は Ursula - Deceiver of All（英語版の番号。ID2KEY の推定は日本版の番号 95 で外れる）。
AI の対戦で extract.js が名前を送ったので `duels/idmap.json`（`3-90` ursula_dec、`3-91` ursula_all、`9-75` max_goof）が
できた。そのあとの2回目:
```
124 states, 40 in my main phase, 12 with differences
     1  RS: deck 49 by the list, 45 on duels.ink
     1  RS: deck 48 by the list, 45 on duels.ink
     1  RS: deck 47 by the list, 44 on duels.ink
     1  RS: deck 45 by the list, 42 on duels.ink
     1  RS: deck 44 by the list, 42 on duels.ink
     1  RS: deck 40 by the list, 37 on duels.ink
     1  RS: deck 39 by the list, 37 on duels.ink
     1  RS: deck 38 by the list, 35 on duels.ink
     1  RS: deck 37 by the list, 35 on duels.ink
     1  ES: deck 46 by the list, 45 on duels.ink
     1  RS: deck 36 by the list, 33 on duels.ink
     1  RS: deck 35 by the list, 33 on duels.ink
game fields: ['activeChallenge', 'allowFreeUndo', 'animationQueue', 'availableActions', 'botGameConfig', 'canCancelInProgressAbility', 'canInitRematch', 'canRequestUndo', 'canRewindAbilityChoice', 'canUndoChoice', 'choiceUndoAbilityName', 'choiceUndoIsLastStep', 'currentPlayer', 'firstPlayer', 'gameEndedAt', 'gameStartedAt', 'hasInkedThisTurn', 'id', 'isBotGame', 'isMatchmaking', 'mulliganInks', 'mulliganState', 'myPlayer', 'nextUndoHasRevealedInfo', 'opponent', 'opponentHasPendingPrompts', 'opponentPlayRestrictions', 'opponentPromptSources', 'opponents', 'pendingPrompts', 'playerCinematicsData', 'playerNames', 'playerUserIds', 'preferences', 'promptSourceCard', 'rematchEnabled', 'replayId', 'stateVersion', 'status', 'triggerBagView', 'turnGateState', 'turnNumber', 'undoDeclineLimitReached', 'victoryReason', 'viewingAs', 'waitingForOpponent', 'winner']
player fields: ['deckCount', 'discard', 'field', 'hand', 'handCount', 'inkDrops', 'inkwell', 'items', 'lore', 'revealKey', 'revealSource', 'revealedCardsThisTurn', 'revealedHand']
card fields: ['abilityCounters', 'appliedEffects', 'cardsUnder', 'damage', 'definitionId', 'exerted', 'hasQuestedThisTurn', 'instanceId', 'justPlayed']
```

- 未対応カードのエラーは消えた。残りは山札枚数の警告だけ（RS で 2〜4 枚、ES で 1 枚、リストの計算のほうが多い）
- duels.ink 側の枚数（手札＋場＋アイテム＋インク＋捨て札＋山札）は毎ターン ES 60、RS 61 で合っている。
  ずれているのは `convert.py` の「見えた札をリストから引く」計算のほう。たぶん引けていない札がある
  （自分のインクが `d: null` で届いていた件、下を参照）

### 3) AI に1戦打たせた

- 自分 ES（先手、AI の指示どおりに画面で操作）、Bot RS（ノーマル、Infinity）。**AI が 20–5 で勝った（10ターン目）**。
  gameId `01a2562f-f536-7422-96d5-6dbeeaedaca3`、replayId `01a2562f-f539-7b87-a7e3-30cb6f7921c4`。
  記録は `duels/logs/01a2562f-f536-7422-96d5-6dbeeaedaca3.jsonl`（84 局面）
- 毎回の `lorcana_check` は `mismatch: []`
- この記録に samples_check をかけた結果:
```
84 states, 36 in my main phase, 11 with differences
     3  shift ディアブロ／忠実なる使い魔: duels 1, engine 0
     2  ES: deck 45 by the list, 44 on duels.ink
     2  ES: deck 40 by the list, 39 on duels.ink
     1  ES: deck 51 by the list, 50 on duels.ink
     1  RS: deck 49 by the list, 46 on duels.ink
     1  RS: deck 47 by the list, 44 on duels.ink
     1  ES: deck 46 by the list, 45 on duels.ink
game fields: []
player fields: []
card fields: []
```
  `shift ディアブロ／忠実なる使い魔: duels 1, engine 0` は誤検出。duels.ink は Diablo - Devoted Herald の
  `validShiftTargets` に場の Diablo - Stone Servant を入れているが、`canShift: false`、
  `shiftDiscardRequirement: {count: 1, cardType: "action"}`（シフトの代わりにアクションを1枚捨てる。手札にアクションが無かった）。
  `convert.check` は `canShift` が true のときだけ `validShiftTargets` を比べるべき

#### つまずいた点

- **extract.js が全部 `d: null`** → advise が `unknown definitionId None`。React の game オブジェクトのカードは
  定義 ID を `id`（"9-75" の形）に持つ（WebSocket の game_update は `definitionId`）。`defOf` が `id` も読むように直した（extract.js）
- 自分のインクウェルが `d: null` で届く（表向きの自分のインクでも）。山札枚数の警告の原因の候補
- 「ES: deck N by the list, N-1 on duels.ink」の警告がほぼ毎回出る
- **AI の対応外**と出たもの:
  - Ursula - Deceiver of All の WHAT A DEAL（歌をもう一度使う）で、2回目の歌の対象選択（select_target）
  - Touch the Sky（ロケーションを選ぶ: chooseYourLocation）
  これらは画面で手で選んだ
- 6ターン目、AI はクエストせずにターン終了を指示した（勝率 0.106。3体ともクエストは 0.074）。
  探索時間 0.04 秒、モデル `checkpoints/exp/pure_m00.npz`。理由は見ていない
- steps に出た変な ID:
  - 捨て札から手札に戻した歌が `drawn:storm`
  - MOVE_TO_LOCATION の `locationInstanceId` が `new:7`
  - Touch the Sky の対象が `ew:8`（`new:8` の先頭が欠けている）
  - 「選択」の step で対象 ID が空
- Elinor の終了時の対象（COORDINATED EFFORTS）は「ターン終了」の後の step として出て、そのとおりで動いた
- Max Goof の PERSONAL SOUNDTRACK: 「解決」→「1インク支払って選ぶ」→ 捨て札から選ぶ →「確定」
- ロケーションへの移動は画面で確認した: キャラにホバー → ポップアップの「移動」→ ロケーションの札をクリック。
  移動したキャラに `locationInstanceId` が付く。送信形式（WebSocket）は取れていない
- マリガンは手札の div ではなく `aria-label="Select <名前> for mulligan"` のボタンを1枚ずつ押して
  「カードN枚を入れ替える」
- 捨て札から選ぶ画面は、札をクリック →「確定」
- 「再戦」はページ全体を読み直すので、extract.js と `__lorcanaBridge()` は毎回入れ直す
- ホバーのポップアップが隣の札にかぶる。ロケーションの上のキャラは札が重なる。
  一度マウスを遠くへ動かしてから、要素の座標（getBoundingClientRect）でホバーする

---

## 10. 66239f5 での続き（2026-12-09、AI 3戦目まで）

- AI は `checkpoints/league1/best_g00.npz`。Bot RS（ノーマル、Infinity）に3連勝:
  - 2戦目 20–3（先手、9ターン）gameId `01a25645-0a24-7ef4-8db4-cc0e6c5cbd0e`
  - 3戦目 21–6（後手、11ターン）gameId `01a2564d-aa5f-79af-90b4-7e945256ef56`。5ターン目は勝率 0.05 だった
- 直った点として確認できたもの:
  - Ursula - Deceiver of All の2回目の歌の対象、Touch the Sky のキャラとロケーションの選択は `choose` で正しく出た
  - samples_check: game1 と1戦目の記録は差分 0
  - 「ID の無い札は名前で探す」（`find`）の step も出た
- このセッションの Claude Code には `lorcana` の MCP が読み込まれていないので、前回と同じく
  `mcp_server.advise/check` をローカル HTTP 経由で呼んだ

### samples_check

```
2戦目: 117 states, 47 in my main phase, 3 with differences
     3  singers 持つんだ熱い心: duels 1, engine 0
     2  play 持つんだ熱い心: duels True (None), engine False
3戦目: 175 states, 83 in my main phase, 0 with differences
```
2戦目の差分は6ターン目。相手の場にキャラがいない（アイテムだけ）とき、duels.ink は Strength of a Raging Fire
（キャラ1体に3ダメージ）を、自分のキャラ（The Huntsman）を対象にしてプレイ・歌唱できるとしている。
エンジンはプレイできないとしている。

### AI の答えの問題

1. **Ursula - Deceiver of All の WHAT A DEAL**: 「解決」のあと、捨て札から歌を選ぶ `select_card`（WHAT A DEAL）で
   `判断できませんでした（'song'）。任意なら断る。`（`answer: decline`）。KeyError のように見える。
   プランは歌い直す前提だったので、手で Let the Storm Rage On を選んだ。その後の対象選択は `choose` が出た（3戦目8ターン目）
2. **Ursula - Deceiver の YOU'LL NEVER EVEN MISS IT**（相手の手札から歌を1枚捨てさせる、必須の `select_card`。
   メッセージは `chooseCardToDiscard`）が「AIの対応外」。候補は相手の公開手札。このときは選べる札が1枚だけだった（3戦目10ターン目）
3. **Elinor の COORDINATED EFFORTS**（ターン終了時の対象）:
   - `select_trigger` と `select_target` が同時に出ているとき、3戦目6ターン目は「必須の選択…AIの対応外」（`answer: manual`）。
     直前のプランでは Scrooge を選ぶことになっていた
   - 10ターン目は `say` に対象が出るが、`choose` も `answer` も付かない
   - Elinor が2体いて相手にキャラがいないとき、`answer: decline` だが、画面は「すべて解決／解決／解決」で「断る」が無い。
     解決したら、何も対象にせず済んだ
4. **Max Goof の PERSONAL SOUNDTRACK**（2戦目4ターン目）: `chooseTriggerOrder` では「解決（…戻してよい: 風よ吹け）」だったが、
   「1インク支払って選ぶ」を押したあとの `select_card` では「使わない（断る）」になった。プランに合わせて戻した。
   3戦目10ターン目は食い違いが無かったが、`select_card` に `choose` が付かない（`say` に名前だけ）
5. プランの中身が step ごとに大きく変わる（例: 3戦目8ターン目、「インク: ディアブロ／石使いの召使い」と「シフト」が出たり消えたり）。
   探索のばらつきだと思うが、記録しておく

### 画面の操作

- **シフト（捨てるコスト付き）**: 手札の札をシフト先のキャラにドラッグ →「捨てるカードを選択」で捨てる札をクリック →「Confirm Shift」。
  `availableActions` に `shiftDiscardRequirement`、`validDiscardCards` が出る。シフトしたキャラはその手番にクエストできた
- **相手の手札を見る効果**（Diablo - Maleficent's Spy の SCOUT AHEAD など）では「対戦相手の手札を見ました」のモーダルが出る。
  「閉じる」を押すまでドラッグが効かない。同じ「閉じる」ボタンがシフトの捨て札選択にもあるので、押し分けに注意
- このモーダルが開いている間、相手の公開手札も `[data-hand-card-id]` で取れてしまう（画面外の y がマイナスの位置）
- ターン終了の確認ダイアログが続けて2回出ることがある（インクが余っているとき？）
- クエスト・チャレンジ・移動のポップアップは、カード要素に `pointerover`/`mouseover` などのイベントを JS で送っても開く
  （マウスを動かさなくてよい。重なった札でも確実）
- 「後攻」を選ぶと「後攻にする」の確認が出る

## 11. 7f4bd64 での続き（2026-12-09、AI 4戦目）

league1/best_g02、MCP の `lorcana_advise` だけで判断。先攻、7ターン目に 20–0 で勝ち。
相手は Belle 1体しか出せず、パラダイスの滝＋TOUCH THE SKY（アースラで2回）で一方的に点を取った。

### 7f4bd64 の修正で直ったもの

- WHAT A DEAL（Ursula - Deceiver of All の歌い直し）の `select_card` に `choose` が付くようになった。
  TOUCH THE SKY も 風よ吹け も、`choose` どおりに捨て札から選んで、そのまま対象選択まで進めた
- Diablo - Devoted Herald の「相手が引いたとき」は、毎回 `resolve`。同じ答えが続くときは `repeat: true` が付く

### 残っている食い違い

1. **シフトの可否**（4ターン目から最後まで）: `mismatch` に
   `shift ディアブロ／忠実なる使い魔: duels 1, engine 0`（のちに duels 2, engine 1）。
   duels.ink は、パラダイスの滝に移動済みの Diablo - Devoted Herald の上へ、手札の Diablo - Devoted Herald をシフトできる
   （`validShiftTargets` にそのキャラ、`shiftDiscardRequirement: {count:1, cardType:"action"}`）。
   エンジンはこれを数えていない。場所にいるキャラはシフト先にならない扱いになっていそう
2. 小さな点: YOU'LL NEVER EVEN MISS IT（Ursula - Deceiver）の `say` に、カード名ではなく instanceId が出る（3戦目の再生で確認）

### 自分の操作ミス（AI のせいではない）

- 3ターン目、アースラ（ea5d）をドラッグするつもりが手札の並びがずれていて、TOUCH THE SKY を Diablo で歌ってしまった。
  対象選択の途中で「能力をキャンセル」を押したら元に戻った（`canCancelInProgressAbility: true`）
- 手札が多い（15〜20枚）と、マウスが手札に入った時点で並びが広がり、事前に測った座標が別の札になる。
  ドラッグの直前に `elementFromPoint` で札の ID を確かめ、違えば止めるようにした。ずれたドラッグは何も起きないことが多い

### クラウド側の対応（2026-12-09）

- 1 のシフト不一致: 原因は場所ではなく「Diablo - Devoted Herald の上に Diablo - Devoted Herald をシフト」を
  エンジンが除外していたこと（`c.key != "diablo_herald"`）。engine.py / engine4.py ともに外した。
  logs/ の4局すべてを `convert.check` で再生して不一致 0（4戦目は 7 状態 → 0）
- 2 の instanceId 表示: 相手の手札 ID は変換表に無いので、`opp.revealedHand` の歌から名前を出すようにした。
  3戦目の再生で `選ぶ: BE PREPARED（Be Prepared）` と出る。歌が複数あって決めきれないときは
  「選ぶ: A > B」と優先順だけ出す（`choose` は付けない）

## 12. 4デッキ版の初回（2026-12-10、AI が AR）

AI = AR（アンバー/ルビー）、Bot ノーマル = RS、Infinity、先攻。モデル `checkpoints/four/best_g02.npz`。
10ターン目に 16–21 で負け。5ターン目までに 6–0、勝率 0.99 まで行ったが、
相手の Sisu - Empowered Sibling 2枚（6・7ターン目）で場のキャラとロケーションをほぼ全部流され、そこから立て直せなかった。
9ターン目に勝率 0.13、10ターン目 0.005。

### 準備

- D4C に「AR」デッキを作った（`data/amber_ruby.json` の 60 枚を英語名にしてインポート）
- Bot 戦の設定で「ボットのデッキ」に自分の RS を選んだ
- 相手が札を見せる前は AE と仮定される（マリガンで `opp_side: AE`）。`opp_deck: "RS"` を付けたら RS になり、
  マリガンの答えも 7枚戻し → 6枚戻し（Elsa を残す）に変わった。
  Claude 側のツール定義が古いまま（再起動前の説明文）でも、`opp_deck` を渡せば通った

### 画面での新しい操作（どれも動いた）

- **カールの家の起動（MOVING DAY）**: ロケーションにマウスを乗せると出るポップアップの、能力の文（`cursor-pointer` の div）をクリック
  → `select_target:MOVING DAY` でキャラ → 移動先のロケーションの順にクリック
- **シュガーラッシュスピードウェイ（ゴール）**: 移動してきたときの誘発は `select_trigger`。「解決」で退場・ロア+3・3枚引く
- **THE ISLANDS I PULLED FROM THE SEA**: `select_card`（`message: chooseCardFromDeck`）でデッキ全体が横並びになる。
  札は `[data-fanned-card-id]`、`img.alt` が英語名。目当ての札を `scrollIntoView` してからクリック →「確定（1/1）」
- **ラプンツェルの GLEAM AND GLOW**: 対象選択のあと `select_numeric`（0〜3 のボタン → 「確定」）
- **野心と牙（Teeth and Ambitions）**: `select_target` が2回（`chooseYourCharacter` → `chooseAnotherCharacterToDealDamageTo`）

### AI の答えが無かったプロンプト

1. THE ISLANDS の `select_card`（デッキから選ぶ）: 「AIの対応外の選択です。解決してください。」だけ。
   直前のターンのプランには「選択: シュガーラッシュスピードウェイ／ゴールライン」が入っていたので、それに従った
2. ラプンツェルの `select_numeric`: `answer: resolve` だけで数が無い。プランの対象（ダメージ3の Gothel）から 3 を選んだ
3. 野心と牙の `select_target` 2回とも: 「必須の選択です…（AIの対応外）」`answer: manual`。プランの「対象: Jebidiah → Sisu〔1枚目〕」に従った

### mismatch

- 3ターン目: `play 野心と牙: duels True (None), engine False`、`singers 野心と牙: duels 1, engine 0`。
  相手の場にキャラがいないとき、duels.ink では野心と牙が出せる（エンジンは出せない扱い）

### その他

- ブラウザの表示領域が 1536x639 になっていた（前回は 695）。座標は毎回 `__pt()` で取り直したので問題なし

## 13. `__lorcanaRun()` の実機テスト（2026-12-10、AI が AR）

AI = AR、Bot ノーマル = RS、先攻。モデル `checkpoints/four/best_g05.npz`（`lorcana_status` で確認）。
11ターン目に 8–22 で負け。3ターン目は勝率 0.76 だったが、相手が Tamatoa・Scar・Scrooge を並べてからは
こちらのキャラが残らず、7ターン目 0.06、10ターン目 0.0。
gameId `01a25bba-436b-7e3f-a887-ef608c69793b`、replayId `01a25bba-4377-7472-b1c0-fdf1f728b0a0`。
流れは MCP.md §3 どおり（extract.js → `__lorcanaBridge()` → 毎手番 `lorcana_advise` → `__lorcanaRun()`）。

pull のあと、MCP サーバーが古いまま残っていた（Claude Code を再起動しても同じプロセス。`/advice` が無く status が返る）。
サーバーのプロセスを止めたらアプリが立て直し、`/advice` が使えるようになった。

### 結果（op ごと）

| op | 素の extract.js | 下のパッチを当てた extract.js | 所要（パッチ後、中央値） |
| --- | --- | --- | --- |
| インク | **×** 2回とも「ドラッグが始まらない」（1・2ターン目） | ○ 5/5 | 765 ms |
| プレイ | 試していない（インクと同じ理由で通らないはず） | ○ 13/14。×1 は「ドラッグが始まらない」（下記） | 912 ms |
| クエスト | 試していない | ○ 6/6。ただし**ドラッグは途中で切れて、ポップアップの方で通っている** | 1431 ms |
| チャレンジ | 試していない | **×** 0/3。「ドラッグが始まらない」2回、「IDの無い札がある」1回 | — |
| ターン終了 | ○（1ターン目、900 ms） | ○ 11/11 | 904 ms |

`__lorcanaRun()` は 21 回呼んだ。`stopped` の内訳: 「ドラッグが始まらない」5、「選択待ち」4、「IDの無い札がある」1。
止まった手はどれも画面で手で操作して通した（チャレンジはホバー →「[C] チャレンジ」→ 対象をクリック、プレイは手札からドラッグ）。

### 手札からのドラッグ（インク・プレイ）が始まらない原因

`drag()` は `[data-hand-card-id]` の要素の中心で pointerdown / mousedown を送るが、2つの理由で React が拾わない:

1. React のハンドラ（`onMouseDown`, `onPointerDown`）は外側の `[data-hand-card-id]` ではなく、その中の div に付いている。
   並びは `IMG` → `DIV[onMouseDown,onPointerDown,onPointerUp,onPointerLeave,onPointerCancel]` → `DIV[onPointerEnter,…]` → … → `[data-hand-card-id]`。
   外側の要素に送ったイベントは子へは届かない
2. 手札の札は下が画面外に出ている（高さ 639 の画面で、札の top 593・高さ 210 → 中心 y 698）。中心の座標は画面の外

内側の `IMG` に、画面内の座標で送るとドラッグが始まる（`body[data-drag-type="character-hand"]` が付く）。
今回はページ内で次のように置き換えて試した（リポジトリの extract.js は変えていない）:

```js
// drag() の先頭
const a0 = center(src);
const a = { x: a0.x, y: Math.min(a0.y, innerHeight - 12) };
const hit0 = document.elementFromPoint(a.x, a.y);
const s0 = (hit0 && src.contains(hit0)) ? hit0 : (src.querySelector("img") || src);
fire(s0, "pointerdown", a.x, a.y);
fire(s0, "mousedown", a.x, a.y);
```

パッチ後のプレイの ×1（10ターン目の Elsa - Concerned Sister）は、クエスト2回の直後。原因は確かめていない。
クエストのポップアップが残っていたか、手札の並びが動いていた可能性がある。同じ札を手でドラッグしたら通った。

### 場の札からのドラッグ（チャレンジ・クエスト）

- 場の札（`[data-field-card-id]`）は外側の要素自体に `onMouseDown`/`onPointerDown` があり、中心も画面内。
  pointerdown のあと 3px 動かすと `data-drag-type="character-field"` が付く。**ところが 6px 動かした時点で消える**（10・16・24・40px でも null）。
  ドラッグは始まるが、次の pointermove で取り消されている。理由はまだ分からない（`onPointerLeave` の可能性）
- クエストは `drag()` が失敗したあと、ポップアップの「[Q] クエスト」の方で通っていた。
  MutationObserver で見ると、1回ごとに `character-field` → すぐポップアップ、の順
- チャレンジにはこの逃げ道が無いので止まる。手での「ホバー → [C] チャレンジ → 対象をクリック」は毎回通った。
  **ATTACK もクエストと同じく、ポップアップ経由で操作するのが早い**（ポップアップは pointerover を JS で送っても開く、§10）
- 「IDの無い札がある」は、プランの1手目で出したキャラ（3ターン目の Beast）がその手番にチャレンジする場合。
  プレイのあと `lorcana_advise` を呼び直したら ID が付いた。仕様どおり

### 選択待ちと分岐（`lorcana_advise` で答えた）

- THE ISLANDS の「デッキから選ぶ」（2回）: `choose_name: "Sugar Rush Speedway - Finish Line"` が出た（§12 の 1 は直った）。
  `[data-fanned-card-id]` の `img.alt` で探して選べる。ただし JS の `el.click()` では選ばれない（「確定（0/1）」のまま）。
  本物のクリックなら選ばれる
- Minnie - Pirate Lookout のインク時の誘発: `select_trigger` は「解決」、続く `select_card` は `choose`（捨て札の Finish Line の ID）。そのとおりに通った
- **ラプンツェルの GLEAM AND GLOW**: AI は「使わない（断る）」（`answer: decline`）。
  duels.ink では `select_target` が `required: true`、`minSelect: 1` で、「断る」のボタンが無い。
  ダメージの無い Minnie を選んだら、数の選択は出ずにそのまま終わった。
  **AI は、必須の対象選択なら「ダメージの無いキャラを選ぶ」と答えるべき**
- 1プランの途中で引くときは、「ここまで実行したら局面を取り直して」の手前で `__lorcanaRun()` が「選択待ち」で止まり、そこで呼び直す流れで問題なかった

### その他

- 1ターン目にドラッグの原因を調べていて数分かかったが、時間ガード（2分 / 残り8秒でターン終了）は働かなかった。
  ガードが動いていたかは確かめていない
- `__lorcanaRun()` のペースは 1 手 0.7〜1.6 秒（クエストは失敗したドラッグの分だけ長い）

## 14. extract.js の画面操作を直した（2026-12-10、AI が AR、2局目）

§13 で分かったことをもとに extract.js を直し、同じ組み合わせ（AR vs Bot ノーマル RS、先攻、four/best_g05）で確かめた。
11ターン目に **20–15 で勝ち**。gameId `01a25bc5-e69d-7b40-99ae-594be42f9731`、replayId `01a25bc5-e6a2-7400-b59a-48330df6c2af`。
試合の途中で直したところがあるので、ページには途中で3回読み直した（下の「途中で直したもの」）。

### 直したところ

1. **手札のドラッグ**: `pressPoint()` で、札の中の「画面内で、ほかの物に隠れていない点」を探し、
   その点にある要素（中の IMG）に pointerdown / mousedown を送る（§13 の原因 1・2）
2. **クエスト・チャレンジ・移動は場のキャラのポップアップで行う**（ドラッグはやめた。§13 のとおり、場の札のドラッグは始まってもすぐ取り消される）:
   - クエスト: 「[Q] クエスト」
   - チャレンジ: 「[C] チャレンジ」→ 対象の札をクリック（`[data-attack-target-id]` は選ぶ状態のときも付いている）
   - 移動: 「[M] 移動」→ ロケーションの札をクリック
   - 対象のクリックは、JS で pointerdown → mouseup → click を送れば通る（本物のクリックは要らない）

### 途中で直したもの（この試合で見つかった）

3. **ポップアップや撃破の直後に、手札のドラッグが一度だけ失敗する**（チャレンジの直後のプレイで1回。§13 のクエスト直後の ×1 も同じと思われる）。
   その場でやり直せば通る。→ 「ドラッグが始まらない」なら 350ms おいて最大4回まで、札を探し直してやり直す
4. **2回続けての移動で、2回目が「画面が反応しない」**（2回とも同じ形）。
   `[data-location-id]` はロケーションの札だけでなく、**そこにいるキャラも入った枠**。1体目が移動したあとは、
   枠の真ん中にそのキャラが乗っていて、クリックがキャラに当たっていた。
   → 移動先はロケーションの札（`[data-field-card-id]`）を先に探し、クリックする点は「その ID の札の上」に限る（チャレンジの対象も同じ）。
   前のキャラのポップアップが開いたままだと、その「移動」を押してしまう心配もあったので、
   ポップアップを開く前に閉じ、カードにいちばん近いポップアップの、クリックできる行（`cursor-pointer`）だけを押すようにした

### 結果（この試合の `__lorcanaRun()` 26回）

| op | 結果 | 備考 |
| --- | --- | --- |
| インク | ○ 8/8 | 1ターン目から（§13 で素のまま失敗していたもの） |
| プレイ | ○ 17/18 | ×1 は上の 3（やり直しを入れる前） |
| クエスト | ○ 5/5 | クエスト2回のすぐ後のプレイも通った |
| チャレンジ | ○ 1/1 | Minnie → Ariel |
| 移動 | ○ 7/9 | ×2 は上の 4（直す前）。ほかに「IDの無い札」で止まったのが 5（仕様どおり、呼び直して通った） |
| ターン終了 | ○ 9/9 | |
| 起動 | — | 対応外（カールの家の MOVING DAY）。3回とも手で行った |

**最後の版（4 を入れたあと）で試せたのは、移動（空のロケーションへ）とクエストだけ**。
チャレンジと「キャラのいるロケーションへの移動」は、4 と同じクリックのしかたを手で（ページの JS で）試して通ったが、
`__lorcanaRun()` からはまだ通していない。
試合のあと、ポップアップで選んでから対象をクリックするまでの最初の待ちを 100ms → 300ms にした（ロケーションの札は
選ぶ状態になる前からあるので、早すぎるクリックを避けるため）。これも画面では未確認

### ほかに見つかったこと

- **時間ガードは働く**: 8ターン目、移動の失敗を調べていたら、2分でターンが自動で終わった（§13 で「働かなかった」と書いたのは、ターンが2分を超える前に済んでいたのかもしれない）
- **カールの家の MOVING DAY を同じターンに2回使うプラン**が出た（6ターン目）。duels.ink は
  `canActivate: false`, `blockedReason: "Already used this turn"`。エンジンは「ターン1回」を、移動で場所が変わったあとに数え直しているように見える。
  `mismatch` には出ない（起動能力は比べていない）
- 5ターン目、インク 4 で手札にキャラがあるのに「ターン終了」だけ（勝率 0.43）。理由は見ていない
- 野心と牙（Teeth and Ambitions）の対象選択2回に `choose` が付くようになった（§12 の 3 は直っている）
- マリガンのボタン（`aria-label="Select … for mulligan"`）は JS の `click()` で選べた

## 15. 最後の版（a64e1bc）の確認（2026-12-10、AI が AR、3局目）

§14 の最後の版の extract.js をそのまま使い、途中で書き換えずに1局。AR vs Bot ノーマル RS、先攻、four/best_g05。
8ターン目に **20–7 で勝ち**。gameId `01a25bd2-6382-7b2a-96ae-6ff10c8f709a`、replayId `01a25bd2-638a-7708-9784-4c176e2842ff`。

### 結果（`__lorcanaRun()` 19回）

| op | 結果 |
| --- | --- |
| インク | ○ 7/7 |
| プレイ | ○ 11/11 |
| 歌う（Elsa が THE ISLANDS を歌う。手札から歌い手へのドラッグ） | ○ 1/1（初めて試した） |
| クエスト | ○ 2/2 |
| チャレンジ | ○ 1/1（Jebidiah → Liquidator） |
| 移動 | ○ 8/8。うち3回は**キャラがもういるロケーションへの移動**（§14 の 4 の場面） |
| ターン終了 | ○ 7/7 |

失敗は 0。止まったのは仕様どおりのものだけ: 「IDの無い札」（呼び直して通した）、「選択待ち」、起動（対応外。手で行った）、
「選択」の step（Finish Line の「退場させる」。手で「解決」）。

§14 で残っていた「チャレンジ」「キャラのいるロケーションへの移動」「対象クリックの最初の待ち 300ms」は、どれもこの試合で通った。

### 起動能力の扱い（この試合での手の回し方）

ページに、AI のプランから起動の step を除いて `__lorcanaRun()` に渡す小さな関数を置いた
（`availableActions` の `canActivate: false` の起動だけを除く）。起動できるものは手で行った:
ロケーションにホバー → ポップアップの能力の行（`cursor-pointer` が1つだけ）→ キャラの札 → 移動先のロケーションの札。
クリックは `__lorcanaRun` と同じく JS（その札の上の点）で通った。
スタートライン（ON YOUR MARKS!）もカールの家と同じ手順で使えた。

### AI 側で残っている問題

1. **カールの家の MOVING DAY をターンに2回**（§14 と同じ）。この試合でも4・5ターン目に出た（duels.ink は `Already used this turn`）
2. **ラプンツェルの GLEAM AND GLOW**（§13 と同じ）: AI は「断る」だが、duels.ink は `required: true` で断れない。ダメージの無いキャラを選んで進めた
3. 起動能力の可否は `mismatch` で比べていない。比べていれば 1 は `mismatch` に出たはず

### §15 の「AI 側で残っている問題」への対応（ログ再生で確認）

1. **カールの家の MOVING DAY をターンに2回** → 直した。duels.ink は使用済みを札の
   `activatedAbilities[].blockedReason: "Already used this turn"` に持っている（札の直下の `canActivate` ではない）。
   変換器がこれを読んでロケーションを「このターン使用済み」にする。ログの該当局面（AR 2試合）では、
   直す前の計画が使用済みのカールの家を「起動」していたが、直した後は起動しない。
2. **ラプンツェルの GLEAM AND GLOW**（ダメージが無いと AI は断りたいが、duels.ink は `required: true`）→
   断れない選択では、ダメージの一番多いキャラ（無ければどれでも。取り除くのは 0）を選ぶ。続く数の選択もそのキャラに合わせる。
3. **起動能力の可否を `mismatch` で比べる** → 追加した（`activate 〜: duels …, engine …`）。
   ロケーションが1つしか無いときのスタートライン（duels.ink は起動可と出すが移動先が無い）は比べない。
4. ついでに: **野心と牙（Teeth and Ambitions）の2つ目の選択**（「別のキャラに2ダメージ」）が「AIの対応外」だった →
   候補ごとに2ダメージを与えた局面を価値ネットで比べて選ぶ。1つ目（自分のキャラ）は、その後の一番よい相手を含めて比べる。

ログ8試合・517局面の再生: 答えられなかった選択 0、起動の不一致 0。

### 探索の広さ（対人戦の既定を広げた）

`mcp_server.py` の既定の探索を `8,4,3,0`（自己対戦と同じ）から `12,6,6,0` に広げた（環境変数 `LORCANA_SEARCH` で戻せる）。
広い探索は同じAI同士で勝率が ES +4、RS +6、AE +11、AR +2 ポイント（`analysis/headroom4_h1.json`）、
旧最強AI（ES/RS）でも +5〜8 ポイント。時間はログの AR 戦25局面で1手 中央値 1.8 秒、最大 6.5 秒（自己対戦が裏で動いている状態で計測）。
