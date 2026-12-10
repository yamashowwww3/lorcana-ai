# PCへの引き継ぎ（2026-12-10）

クラウドのセッションから、PC で動く Claude Code へ作業を移すためのメモ。
PC側の Claude はまずこれを読むこと。

## 守ること

- **ユーザーへの返事は日本語。** 途中経過も日本語で書く。
- 対人用のAI対戦ツールは作らない。ランク戦や対人戦では、WebSocket に直接アクションを送らない。
- **リポジトリは公開。** kamishow の書き出し（kamishow_export.json）と個人情報は入れない。
- コミットは main に入れ、同じものを duels にも push する。手順は次のとおり。
  ```
  git fetch -q origin
  (git merge-base --is-ancestor origin/main HEAD || git merge -q --no-edit origin/main)
  git merge-base --is-ancestor origin/duels HEAD
  git -c push.negotiate=true push -q -u origin main
  git push -q origin main:duels
  ```
  強制 push はしない。selfplay/ は gitignore されているので、入れるときは `git add -f`。
- 報告で使う言葉は、入れ替え戦、昇格／据え置き、最強AI、挑戦者、基準役AI、ES/RS専用の旧最強AI、世代N、物差し。

## 目標（ユーザーから）

ES・RS・AR・AE の4デッキすべてを、ES/RS専用の旧最強AI（checkpoints/league1/best_g02.npz）と同じ強さにする。

- AI同士だけで勝てる部分最適にならないようにする。
- 相手の公開カラーを使う（アーキタイプ → 相性 → カードの評価）。
- 物差し（旧最強AIとの ES対RS）で、45〜50% を目指す。

## 今の状態（12/10 06:30 更新）

- **役割分担**
  - 学習ループ（fourb）はクラウドのセッションで動かし続ける。PC はアドバイザー専用で、ループは回さない。
  - 2時間ごとの確認・報告もクラウドのセッションで動いている。
- **duels のアドバイザー**
  - 4デッキ用のモデルは `checkpoints/current4.txt` の checkpoints/fourb/best_g09nd.npz（12/10 11:20 UTC に世代7から差し替え。世代9のデータで「旧最強AIの値だけで学ぶ仕上げ」を外して学習し直したもの。入れ替え戦で世代7に 53.1%、物差しは世代7と同じ 41.5%。保存済みの517局面はすべて答えられた）。PC では duels を pull してから Claude アプリを再起動し、lorcana_status で best_g09nd になっているか確かめる。
  - 検索の既定は 12,6,6,0。マリガンは hand_human（AI戦で損なし、人間の選択に近い）。
  - 12/10 夕方から: 相手が Steelsong（アンバー/スティール）や Bounce（アメジスト/ルビー、マダム・ミム）のカードを出したとき、代理カード（効果なし）ではなく本物の効果で読む（envdecks4.py）。人間のリプレイ 313 試合で確認し、エラー 0。pull と再起動のあとは、この2デッキのカードに「代理カード」の注意が出なくなる。
  - コードを pull したら Claude Code を開き直して MCP サーバーを起動し直す（モデルの差し替えだけなら不要だが、エンジンや変換の修正は再起動まで反映されない）。
  - `lorcana_status` の `model_four_decks` で使っているモデルを確かめられる。
  - 新しいモデルに差し替えたら、`py tools\replay_advisor.py` で、保存済みの対戦ログに全部答えられるか確かめる。
- **fourb ループの結果**（相性を打ち消した edge で見る。「どのデッキが弱い」とは言わない）
  - 世代1・3・5・7が昇格。世代7は世代5に 53.3%（edge ES 51.2 / RS 52.1 / AE 53.6 / AR 56.2）。
  - 基準役AI戦 83.8% → 88.1%。物差し（旧最強AIとの ES対RS）は 41.0% → 41.5%（目標 45〜50%）。
  - 人間の試合（kamishow の13人のリプレイ 454 試合）での勝敗予測も世代ごとに良くなっている（analysis/human_value_eval.md）。
- **12/10 に直した不具合**
  - スクルージ（抜け目ない守銭奴）の無料プレイで、代理アイテム（4デッキ以外の札）が場にあるとアドバイザーが止まっていた。
- **マリガン**: 相手を見るかどうかで差はなかった（1,600戦で 50.4%）。デッキに最善の手を目指す今の方式のまま。
- **kamishow**: 書き出しとリプレイ 762 件はクラウドで分析中（リポジトリには集計だけ）。人間とAIの打ち手の比較は analysis/human_vs_ai_play.md に出る。

## 速さの目安

`python3 tools/speed_test.py` の結果。クラウド（4コア、Xeon 2.3GHz）は 1時間に3,816局だった。

## やり残し（PC側）

1. 次の duels の対戦で、相手のカラーの欄が取れているか確かめる（`lorcana_advise` の結果に相手の色が出ているか）。
2. 対戦でアドバイザーが止まった・おかしな手を出した局面があれば、duels/logs に残る。ログをコミットして main と duels に push し、どの試合のどの場面かをユーザー経由でクラウドのセッションに伝える。
