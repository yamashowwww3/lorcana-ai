#!/bin/bash
# League loop 1 (after round 1): settings from round 1
#  - label: game result only (--margin-w 0): retrained net 54.0% vs the old best (1000 games),
#    the usual label 51.4% -> start from that net (checkpoints/exp/pure_m00.npz)
#  - draw-robust search (+redraw=1): 49.6% vs the usual search -> not used
#  - pool: ancestors, the old best, the old best with a style on top, the exploiter of round 1
# Restartable (league.py resumes from selfplay/league1/state.json).
cd "$(dirname "$0")"
until grep -q "round1b: DONE" selfplay/pipeline.log 2>/dev/null; do sleep 30; done
L=selfplay/pipeline.log
X=$(python3 -c "import json; print(json.load(open('selfplay/exploit1/state.json'))['cur'])")
B=checkpoints/loop3/best_g04.npz
POOL="checkpoints/model_s10000.npz:8,4,3,0;checkpoints/loop/best_g01.npz:8,4,3,0;checkpoints/loop2/best_g04.npz:8,4,3,0"
POOL="$POOL;$B:8,4,3,0;$B:8,4,3,0~race*0.5;$B:8,4,3,0~control*0.5;$B:8,4,3,0~hoard*0.5;$B:8,4,3,0~balanced*1.0"
[ "$X" != "$B" ] && POOL="$POOL;$X:8,4,3,0"
grep -q "league1: start" $L || echo "$(date -u '+%m-%d %H:%M:%S') league1: start (exploiter $X)" >> $L
python3 league.py --name league1 --best checkpoints/exp/pure_m00.npz --pool "$POOL" --gens 8 \
  --margin-w 0 --boot "selfplay/loop2/g*/*.npz;selfplay/loop3/g*/*.npz;selfplay/hand/g*/*.npz;selfplay/pol/g*/*.npz;selfplay/exploit1/g*/*.npz" \
  >> selfplay/league1.out 2>&1 || { echo "$(date -u '+%m-%d %H:%M:%S') league1: FAILED" >> $L; exit 1; }
echo "$(date -u '+%m-%d %H:%M:%S') league1: DONE" >> $L
