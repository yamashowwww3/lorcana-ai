#!/bin/bash
# Four-deck AI (ES, RS, AE, AR in any pairing): one model, loop4.py.
# league1 (ES/RS only) is paused after the generation it is in, to give the
# CPU to this loop; `bash run_league1.sh` resumes it at its next generation.
# Restartable (loop4.py resumes from selfplay/four/state.json).
cd "$(dirname "$0")"
L=selfplay/pipeline.log
log() { echo "$(date -u '+%m-%d %H:%M:%S') $*" >> $L; }
if pgrep -f "league.py --name league1" > /dev/null; then
  G=$(python3 -c "import json; print(json.load(open('selfplay/league1/state.json'))['gen'])")
  until [ "$(python3 -c "import json; print(json.load(open('selfplay/league1/state.json'))['gen'])")" -gt "$G" ]; do sleep 30; done
  pkill -f run_league1.sh; pkill -f "league.py --name league1"; sleep 5
  log "league1: paused after generation $G (the CPU goes to the four-deck loop)"
fi
grep -q "four: start" $L || log "four: start"
python3 loop4.py --name four --gens 12 --heavy RS-AR,AR-RS,RS-AE,AE-RS --heavy-from 4 --champ-train 400 --champ-train-from 5 >> selfplay/four.out 2>&1 || { log "four: FAILED"; exit 1; }
log "four: DONE"
