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

## 今の状態

- **duels のアドバイザー**
  - 4デッキ用のモデルは `checkpoints/current4.txt` の checkpoints/fourb/best_g05.npz（12/10 に g03 から差し替え。保存済みの517局面はすべて答えられた）。
  - 検索の既定は 12,6,6,0。
  - 新しいモデルに差し替えたら、`python3 tools/replay_advisor.py` で、保存済みの対戦ログに全部答えられるか確かめる。
- **fourb ループ**
  - 名札つきの特徴量 4b を使う。旧最強AIの評価を教師ラベルとして混ぜ、学習のあとに蒸留を1回入れる。
  - 再開は `./run_fourb.sh --workers <PCのコア数>`。analysis/fourb_state.json から続きを始める。
  - 学習時のメモリは最大 9GB ほど。足りなければ `--max-files 600` を足す（4.5GB ほど）。
  - 自己対戦のデータ（selfplay/fourb）はクラウドに置いてきたので、PCでは集め直しになる。
  - これまでの結果は analysis/fourb_log.txt にある。
    - 世代1・世代3・世代5が昇格した。
    - 物差しは、世代3で 31%、世代5で 41%。世代5は蒸留入りで、入れ替え戦は 56.4%。
- **マリガン**
  - ユーザーの指針を mull_guide.py に入れた。`guide`（指針どおり）と `hand_guide`（指針を守る範囲でAIが選ぶ）の2つ。
  - 今のAIのマリガンとの比較（各800戦）は途中で止めた。結果がまだなら、PCでやり直す。
    ```
    python3 ab_play.py --tag mull_guide --model checkpoints/fourb/best_g03.npz --n 800 --a '{"mull_mode":"guide"}' --b '{"mull_mode":"hand"}' --workers <コア数>
    python3 ab_play.py --tag mull_hand_guide --model checkpoints/fourb/best_g03.npz --n 800 --a '{"mull_mode":"hand_guide"}' --b '{"mull_mode":"hand"}' --workers <コア数>
    ```
  - 勝った方を、duels のアドバイザーの4デッキ用マリガンに使う（今は model4 のネットを使っている）。
- **kamishow**
  - ログインが必要。PC のブラウザ（Claude in Chrome、`claude --chrome`）で開けるなら、直接読む。
  - 読めないときは、ユーザーに duels/kamishow_export.js をコンソールで実行してもらう。
  - 読めたら、次の2つをする。
    1. サイトのマリガン分析を analysis/mull_hand.md と比べる。
    2. 4デッキと同じ色の人間の対戦から、相手ごとの打ち方を学ぶ。
- **2時間ごとの報告**はクラウドのセッション向けだったので止めた。PC で必要なら作り直す。

## 速さの目安

`python3 tools/speed_test.py` の結果。クラウド（4コア、Xeon 2.3GHz）は 1時間に3,816局だった。

## やり残し

1. マリガンの比較を終え、duels のマリガンに反映する。
2. kamishow の人間の対戦から、相手ごとの打ち方とマリガンを学ぶ。
3. fourb ループを続ける。蒸留で ES対RS 以外の組み合わせが下がっていないか見る。下がるなら、ほかの局面を混ぜて蒸留する。
4. 次の duels の対戦で、相手のカラーの欄が取れているか確かめる。
