# lorcana-ai

ディズニー・ロルカナの対面「エメラルド・スティール（ES）vs ルビー・サファイア（RS）」を、
AI同士の自己対戦で分析するためのプログラム一式。

- ゲームのルールを再現したシミュレーター（画面なし）
- 勝ち負けから盤面の良さを学習するAI（1手読み → 先読み）
- マリガン・インク置き・プレイ傾向・勝てる展開の集計

分析結果のレポート：
- 先読みAI版（最新）：https://claude.ai/artifact/Q9d4eGTwcv7CKrSBPzQs3L
- 1手読みAI版（10万戦）：https://claude.ai/artifact/VCpZNgEJ2NfbhuXnpYz2bP

## 動かし方

Python 3 と numpy だけで動く。

```bash
pip install numpy
python3 test_engine.py                 # ルールのテスト（30件）
python3 eval_search.py checkpoints/model_s10000.npz checkpoints/model_final.npz 400 10,5,4
```

## ファイル

| ファイル | 内容 |
| --- | --- |
| `engine.py` | ゲームエンジン。総合ルールv2.3.0に沿って、両デッキの全カードの効果を実装 |
| `data/` | 2つのデッキのカードデータ（コスト、インク可否、能力テキストなど） |
| `agent.py` | 特徴量、価値ネット（numpyのMLP）、1手読みAI、マリガンモデル |
| `search.py` | 先読みAI。自分のターン全体をビームサーチし、相手の手札を配り直して次の相手ターンも試す |
| `train.py` | 1手読みAIの自己対戦学習（10万戦） |
| `train_search.py` | 先読みAI同士の自己対戦による追加学習（1万戦） |
| `mull_experiment.py` / `mull_fit.py` | 初手を無作為に戻す実験と、マリガンモデルの再学習 |
| `evaluate.py` / `eval_search.py` | 新旧モデルを同じ相手と戦わせて強さを比べる（先攻・後攻半々） |
| `analyze.py` / `analyze_search.py` | カードごとの使われ方、ロア推移などの集計 |
| `collect_games.py` / `analyze_report.py` | 先読みAI同士の対戦ログ（盤面つき）を保存し、勝てる展開・理想ムーブを集計 |
| `checkpoints/` | 学習済みモデル。`model_final.npz` は1手読みの最終版、`model_s10000.npz` は先読み用の最終版 |
| `analysis/` | 集計結果（JSON）、対戦ログのサンプル、対戦の生データ（`raw/`） |

## 主なコマンド

```bash
# 1手読みAIの学習（途中から再開するときは --resume）
python3 train.py --games 100000 --gen 400

# 先読みAI同士で1万戦の追加学習
python3 train_search.py --games 10000

# 先読みAI同士の対戦ログを集めて、勝てる展開・理想ムーブを集計
python3 collect_games.py s10000 3200
python3 analyze_report.py

# マリガンの無作為化実験とモデルの再学習
python3 mull_experiment.py 100000 40000
python3 mull_fit.py
```

## 注意

- 数字はすべてAI同士の対戦から出したもので、人間同士の対戦では変わりうる。
- 相手の手札は見えない前提で、公開情報から無作為に配り直して読んでいる。
- `analysis/mull_rows.json` は容量が大きいので、圧縮した `mull_rows.json.gz` だけを置いている（`mull_fit.py` はどちらでも読める）。
