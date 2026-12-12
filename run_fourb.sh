#!/bin/bash
# Start (or resume) the fourb loop. It resumes from analysis/fourb_state.json and checkpoints/fourb/.
# Peak memory is about 9 GB while training on 1200 files; on a smaller machine lower --max-files (600 ≈ 4.5 GB).
cd "$(dirname "$0")"
mkdir -p selfplay
# From gen 11 there is no distil epoch (--distil-epochs 0): it made validation worse every generation, and on gen 9's
# data the net without it won the gate 53.1% (49.7% with it, same deals) with the yardstick unchanged (41.5%).
# Gens 12-23: 400 games per generation of our four decks against the environment decks (envdecks4: Steelsong,
# Bounce) were training data too.
# From gen 14 (--continue-cand 0.48): after a kept candidate with a gate score of 48% or more, the next candidate goes on
# training from it, not from the best again.
# From gen 24 (--focus AE,AR): the user plays AE or AR in ranked games. Self-play, the pool games and the gate play only
# AE and AR against the decks met in human ranked play (--field, weights from analysis/human_meta.md: RS 19%,
# ES 13%, AE 13%, Steelsong 9%, Bounce 8%, AR 5%), both seats. Gens 10-21 were all kept with the experience spread
# over 16 pairings plus the ES vs RS games with the old ES/RS champion (560 a generation); those champion games stop
# (--champ-self 0 --champ-train 0) and the experience goes to the matchups played against people.
# From gen 32 (--soup 4): gens 25-31 were all kept (gate 0.47-0.52), but the weight average of those 7 candidates
# beat best_g24 53.0% over 1679 games and became best_g31. Once 4 candidates have been kept since the last
# promotion, their average (at most the latest 8) also plays the gate after each kept candidate.
python3 loop4.py --name fourb --gens 60 --feat 4b --init checkpoints/four/best_g05.npz \
  --self-games 2000 --pool-games 200 --gate-games 800 --bench-games 160 \
  --champ-games 200 --champ-self 0 --champ-train 0 \
  --focus AE,AR --field RS:4,ES:3,AE:3,SS:2,BM:2,AR:1 --focus-from 24 \
  --mull hand --mull-eps 0.3 \
  --max-files 1200 --train-min-games 4000 --lr 2e-4 --epochs 1 --l2 3e-3 \
  --teacher checkpoints/league1/best_g02.npz --teacher-w 0.5 --distil-epochs 0 \
  --env-games 400 --env-from 12 --continue-cand 0.48 --soup 4 \
  "$@" >> selfplay/fourb.out 2>&1
