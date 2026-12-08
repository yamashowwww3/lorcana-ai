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
