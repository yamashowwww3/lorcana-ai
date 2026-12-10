#!/bin/bash
# Start (or resume) the fourb loop. It resumes from analysis/fourb_state.json and checkpoints/fourb/.
# Peak memory is about 9 GB while training on 1200 files; on a smaller machine lower --max-files (600 ≈ 4.5 GB).
cd "$(dirname "$0")"
mkdir -p selfplay
# From gen 11 there is no distil epoch (--distil-epochs 0): it made validation worse every generation, and on gen 9's
# data the net without it won the gate 53.1% (49.7% with it, same deals) with the yardstick unchanged (41.5%).
# From gen 12, 400 games per generation of our four decks against the environment decks (envdecks4: Steelsong,
# Bounce) are training data too: the net also learns two decks of the real-world field, not only the four.
python3 loop4.py --name fourb --gens 30 --feat 4b --init checkpoints/four/best_g05.npz \
  --self-games 1200 --pool-games 200 --gate-games 800 --bench-games 160 \
  --champ-games 200 --champ-self 400 --champ-train 160 \
  --heavy AR-ES,AR-RS,AR-AE,AE-ES,AE-RS,AE-AR --mull hand --mull-eps 0.3 \
  --max-files 1200 --train-min-games 4000 --lr 2e-4 --epochs 1 --l2 3e-3 \
  --teacher checkpoints/league1/best_g02.npz --teacher-w 0.5 --distil-epochs 0 \
  --env-games 400 --env-from 12 \
  "$@" >> selfplay/fourb.out 2>&1
