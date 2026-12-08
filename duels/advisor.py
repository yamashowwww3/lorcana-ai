"""The AI as an advisor for a duels.ink game: state in, moves out.

  advise(state)   -> what to do now: the mulligan, the plan for my turn, or
                     the answer to a prompt (trigger / target choice)

`state` is a duels.ink game (raw, or compact from duels/extract.js).
The model is the one named in checkpoints/current.txt (the current best).

Re-planning: a plan reads my whole turn, but cards drawn mid-turn are not
known in advance. Steps up to the first draw are safe to play
("do_now"); after that, call advise again with the new state.
"""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

import convert as C  # noqa: E402
from agent import mull_candidates, mull_feat  # noqa: E402
from engine import DEFS  # noqa: E402
from model import Model  # noqa: E402
from search2 import SearchAgent2  # noqa: E402

ROOT = C.HERE
DEFAULT_MODEL = "checkpoints/loop3/best_g04.npz"
_MODELS = {}

# cards whose "may" choices the engine makes by itself (engine.py): the
# advice is the engine's choice
AUTO = {
    "diablo_herald": "相手が引いたとき: デッキが7枚以上なら引く（解決）、6枚以下なら断る",
    "pawpsicle": "出たとき: デッキが7枚以上なら引く（解決）、6枚以下なら断る",
    "diablo_spy": "相手の手札を見る（解決）",
}
# cards whose choices the engine leaves to the player (pending decisions)
PENDING = {"muses": "muse", "ursula_all": "ursula_replay", "max_goof": "maxgoof", "coil": "coil",
           "maurice": "maurice", "elinor": "elinor", "scar": "scar_ready", "tamatoa_shiny": "return_item"}


def model_path():
    f = os.path.join(ROOT, "checkpoints", "current.txt")
    if os.path.exists(f):
        p = open(f).read().split()[0]
        if os.path.exists(os.path.join(ROOT, p)):
            return p
    return DEFAULT_MODEL


def get_model(path=None):
    path = path or model_path()
    if path not in _MODELS:
        _MODELS[path] = Model.load(os.path.join(ROOT, path))
    return path, _MODELS[path]


class Advisor:
    def __init__(self, search="8,4,3,0", model=None, seed=None):
        self.search = tuple(int(x) for x in search.split(","))
        self.model_name, self.model = get_model(model)
        self.rng = random.Random(seed)
        self.last = None            # last plan given: (stateVersion, steps)

    # -------------------------------------------------------------- entry
    def advise(self, state):
        t0 = time.time()
        st = C.compact(state)
        conv = C.to_engine(st, seed=self.rng.randrange(1 << 30))
        g, pm = conv.g, conv.me
        me = g.P[pm]
        head = {"model": self.model_name, "my_side": me.side,
                "score": f"自分 {me.lore} - 相手 {g.P[1 - pm].lore}",
                "warnings": conv.warnings}
        if g.winner is not None:
            return {**head, "kind": "over", "say": "試合は終わっています。"}
        if st.get("status") == "mulligan":
            return {**head, **self.mulligan(st, conv)}
        prompts = [p for p in st.get("prompts") or [] if p.get("player") in (None, st.get("viewingAs"))]
        if prompts:
            return {**head, **self.prompt(st, conv, prompts[0])}
        if g.active != pm:
            return {**head, "kind": "wait", "say": "相手の手番です。自分の手番か、選択（誘発など）が来たら呼んでください。"}
        out = {**head, **self.turn(st, conv)}
        out["mismatch"] = [x for x in C.check(st) if "deck list" not in x]
        out["sec"] = round(time.time() - t0, 2)
        return out

    # ----------------------------------------------------------- mulligan
    def mulligan(self, st, conv):
        g, pm = conv.g, conv.me
        side = g.P[pm].side
        hand = list(g.P[pm].hand)
        first = g.first == pm
        cands = mull_candidates(hand)
        q = self.model.mnets[side].predict([mull_feat(side, hand, c, first) for c in cands])
        order = list(np.argsort(-q))
        best = cands[order[0]]
        ids = C.HandIds(conv)
        put = [{"card": C.label(k), "instanceId": ids.take(k)} for k in best]
        alts = [{"put_back": [C.jp(k) for k in cands[j]], "win": round(float(q[j]), 3)} for j in order[:3]]
        mull = st.get("mull") or {}
        say = ("手札をキープ" if not best else
               "戻す: " + "、".join(C.jp(k) for k in best) + f"（{len(best)}枚）")
        return {"kind": "mulligan", "first": first, "say": say, "put_back": put,
                "duels": {"type": "MULLIGAN", "selectedCardIds": [p["instanceId"] for p in put]},
                "alternatives": alts, "how": "戻す札を1枚ずつクリック →「カードN枚を入れ替える」（なければ「手札をキープ」）",
                "mulligan_state": mull}

    # --------------------------------------------------------------- turn
    def turn(self, st, conv):
        g, pm = conv.g, conv.me
        w, k, d, ow = self.search
        ag = SearchAgent2(self.model, w, k, d, opp_width=ow, rng=self.rng)
        res = ag.evaluate_plans(g, pm)
        value, _, path = res[0]
        steps, do_now = self.describe(g, conv, path)
        self.last = ((st.get("id"), st.get("turnNumber")), steps)
        alts = []
        for v, _, p in res[1:3]:
            s2, _ = self.describe(g, conv, p)
            alts.append({"win": round(float(v), 3), "steps": [s["text"] for s in s2][:6]})
        say = " → ".join(s["text"] for s in steps[:do_now])
        if do_now < len(steps):
            say += f"（ここまで実行したら、局面を取り直してもう一度呼ぶ。残り{len(steps) - do_now}手は引いた札で変わる）"
        return {"kind": "turn", "win_estimate": round(float(value), 3), "do_now": do_now, "steps": steps,
                "say": say, "alternatives": alts}

    def describe(self, g, conv, path):
        """Steps of a plan; do_now = how many are certain (up to and
        including the first one that draws or reveals cards)."""
        c = g.clone()
        hand = C.HandIds(conv)
        steps, do_now = [], None
        for _, a in path:
            if c.winner is not None or c.active != conv.me:
                break
            if a not in c.legal_actions():
                steps.append({"text": "（以降は引いた札しだい）", "op": "replan"})
                break
            info = C.step_info(c, conv, a, hand)
            n_deck = len(c.P[conv.me].deck)
            c.step(a)
            drew = a[0] != "end" and len(c.P[conv.me].deck) < n_deck
            if drew:
                info["draws"] = True
            steps.append(info)
            if drew and do_now is None:
                do_now = len(steps)
        if do_now is None:
            do_now = len(steps)
        return steps, do_now

    # ------------------------------------------------------------- prompt
    def prompt(self, st, conv, pr):
        """A choice duels.ink asks of me (trigger, target...)."""
        ptype = pr.get("type")
        trig = (pr.get("triggers") or [{}])[0]
        src = trig.get("sourceCardId") or pr.get("sourceCardId")
        name = trig.get("sourceCardName") or pr.get("sourceCardName")
        key = None
        try:
            key = C.card_key(src, name, st.get("names")) if (src or name) else None
        except C.UnsupportedCard:
            key = None
        base = {"kind": "prompt", "prompt_type": ptype, "source": C.label(key) if key else name}
        # 1. the plan of this turn already chose: a trigger of the same card
        #    (resolve or decline), or a target among the ones duels.ink offers
        #    (by instanceId; by card name for cards that entered play during the plan)
        plan = self.last[1] if self.last and self.last[0] == (st.get("id"), st.get("turnNumber")) else []
        if ptype == "select_trigger":
            for s in plan:
                used = s.setdefault("_used", [])
                if (s.get("op") == "選択" and "trigger" not in used and key is not None
                        and PENDING.get(key) == s.get("pending_kind")):
                    used.append("trigger")
                    if s["answer"] == "decline":
                        used += ["target", "location"]
                    return {**base, "say": ("断る" if s["answer"] == "decline" else "解決") + f"（{s['prompt']}: {s['choice']}）",
                            "answer": s["answer"], "from_plan": True}
        valid = [v for v in (pr.get("validTargets") or pr.get("cardInstanceIds") or [])
                 if v not in set(pr.get("nonSelectableCardIds") or [])]
        if valid:
            vkey = {v: conv.iid2key.get(v) for v in valid}
            want_loc = "location" in str(pr.get("message", "")).lower()
            # steps whose targets duels.ink asks for after the move (not challenges, moves:
            # their target is part of the move); the step of the prompt's source card first
            src_i = pr.get("sourceCardInstanceId") or trig.get("sourceCardInstanceId")
            src_k = conv.iid2key.get(src_i)
            cands = [s for s in plan if s.get("op") in ("プレイ", "歌う", "選択", "起動", "プレイ（別コスト）")]
            cands.sort(key=lambda s: 0 if (src_i and s.get("cardInstanceId") == src_i)
                       or (src_k and s.get("cardKey") == src_k) else 1)
            for s in cands:
                used = s.setdefault("_used", [])
                for f in (("location", "target") if want_loc else ("target", "location")):
                    if f in used or f + "Key" not in s:
                        continue
                    iid, k = s.get(f + "InstanceId"), s.get(f + "Key")
                    pick = iid if iid in valid else None
                    if pick is None and k is not None and iid not in valid:
                        same = [v for v in valid if vkey.get(v) == k]
                        pick = same[0] if same else None
                    if pick is not None:
                        used.append(f)
                        if s.get("op") == "選択":
                            used.append("trigger")
                        return {**base, "say": f"選ぶ: {s.get(f)}（{pick}）", "choose": pick, "from_plan": True}
        # 2. decided by the engine's own rule
        g, pm = conv.g, conv.me
        if key in AUTO:
            deck = len(g.P[pm].deck)
            ok = deck > 6 if key in ("diablo_herald", "pawpsicle") else True
            return {**base, "say": ("解決" if ok else "断る") + f"（{AUTO[key]}）",
                    "answer": "resolve" if ok else "decline"}
        # 3. a choice the AI makes: search with the decision pending
        if key in PENDING and g.active == pm:
            g.pending = [{"kind": PENDING[key]}]
            if key == "scar":
                g.pending[0]["uid"] = next((c.uid for c in g.P[pm].chars if c.key == "scar"), None)
            try:
                ag = SearchAgent2(self.model, *self.search[:3], opp_width=self.search[3], rng=self.rng)
                _, _, path = ag.evaluate_plans(g, pm)[0]
                a = path[0][1]
                info = C.step_info(g, conv, a, C.HandIds(conv))
                return {**base, "say": f"{info.get('prompt')}: {info.get('choice')}", "step": info}
            except Exception as e:     # noqa: BLE001
                return {**base, "say": f"判断できませんでした（{e}）。任意なら断る。", "answer": "decline"}
        if trig.get("optional") is False or pr.get("required"):
            return {**base, "say": "必須の選択です。光っている候補から選んでください（AIの対応外）。", "answer": "manual"}
        return {**base, "say": "AIの対応外の選択です。解決してください。", "answer": "resolve"}


def main():
    import argparse
    ap = argparse.ArgumentParser(description="advice for one duels.ink state (JSON file)")
    ap.add_argument("state")
    ap.add_argument("--search", default="8,4,3,0")
    args = ap.parse_args()
    st = json.load(open(args.state, encoding="utf-8"))
    print(json.dumps(Advisor(args.search).advise(st), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
