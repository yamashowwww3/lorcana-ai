"""The AI as an advisor for a duels.ink game: state in, moves out.

  advise(state)   -> what to do now: the mulligan, the plan for my turn, or
                     the answer to a prompt (trigger / target choice)

`state` is a duels.ink game (raw, or compact from duels/extract.js).
Decks: found from the cards seen (convert.decks_of). ES vs RS uses the
ES/RS model named in checkpoints/current.txt; any other pairing (the
Amber decks, mirrors) the four-deck model (checkpoints/current4.txt, else
the four-deck loop's best, else the heuristic).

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
from engine4 import DEFS  # noqa: E402,F401
import engine4 as E  # noqa: E402
from model import Model  # noqa: E402
from model4 import HeuristicModel4, Model4  # noqa: E402
from search2 import SearchAgent2  # noqa: E402
from search4 import SearchAgent4  # noqa: E402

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
# ability names on duels.ink prompts -> card
ABILITY = {"PERSONAL SOUNDTRACK": "max_goof", "WHAT A DEAL": "ursula_all", "COORDINATED EFFORTS": "elinor",
           "YOU'LL NEVER EVEN MISS IT": "ursula_dec", "SCOUT AHEAD": "diablo_spy", "CIRCLE FAR AND WIDE": "diablo_herald",
           # actions in resolution are in no zone the converter maps
           "THE ISLANDS I PULLED FROM THE SEA": "islands", "TEETH AND AMBITIONS": "teeth",
           "GLEAM AND GLOW": "rapunzel"}
# an action's ability on duels.ink is named after the card
ACTION_ABILITY = {C.EN[k].upper(): k for k in C.EN if k in C.DEFS and C.DEFS[k].type == "action"}
# cards whose choices the engine leaves to the player (pending decisions)
PENDING = {"muses": "muse", "ursula_all": "ursula_replay", "max_goof": "maxgoof", "coil": "coil",
           "maurice": "maurice", "elinor": "elinor", "scar": "scar_ready", "tamatoa_shiny": "return_item",
           # Amber/Emerald
           "bobby": "bobby", "finnick": "finnick", "kit": "kit", "lilo": "lilo", "tramp_enterprising": "tramp_pump",
           "nani": "search", "lady_park": "return_cheap", "tramp_street": "tramp_draw",
           # Amber/Ruby
           "rapunzel": "rapunzel", "islands": "islands", "minnie": "minnie", "balloons": "balloons",
           "speedway_finish": "finish"}
# pending decisions that are about a card of mine in play (its uid in the decision)
PENDING_UID = {"scar_ready", "tramp_pump", "tramp_draw", "finish", "balloons"}
# yes/no labels of duels.ink prompts
LABELS = {"optionPutInHand": "手札に加える", "optionPutOnBottomOfDeck": "デッキの一番下に置く"}
# triggers that draw, then make me discard: the discard is its own choice
DRAW_DISCARD = {"bobby", "tramp_street"}


def stand_ins(side, hand):
    """{index in hand: a card of the deck list} for the hand's cards that are
    not in the list (or more copies than it has): the list's card left over
    after the hand closest in type, cost and inkability."""
    rest = list(E.DECKS.get(side) or [])
    out = []
    for i, k in enumerate(hand):
        if k in rest:
            rest.remove(k)
        else:
            out.append(i)
    sub = {}
    for i in out:
        d = C.DEFS.get(hand[i])
        pool = sorted(set(rest))
        if not pool:
            continue
        if d is not None:
            same = [x for x in pool if C.DEFS[x].type == d.type] or pool
            x = min(same, key=lambda x: (abs(C.DEFS[x].cost - d.cost), C.DEFS[x].inkable != d.inkable))
        else:
            x = pool[0]
        rest.remove(x)
        sub[i] = x
    return sub


def unsub(put, hand, mhand):
    """The cards put back (keys of mhand, the hand with stand-ins) as keys of
    the real hand."""
    left = list(range(len(hand)))
    out = []
    for k in put:
        # the same key in both: the card itself first, then the one it stands in for
        i = next((i for i in left if mhand[i] == k and hand[i] == k), None)
        if i is None:
            i = next(i for i in left if mhand[i] == k)
        left.remove(i)
        out.append(hand[i])
    return out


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


_HANDS = {}
HUMAN_LAM = 0.1       # weight of human players' mulligan habits (kamishow) in the four-deck mulligan; 12/12
                      # self-play, 0 against 0.1: 51.6% +-1.3 (6016) with the g24 hand model, 49.9% +-1.5 (3998)
                      # with g29 (Beast fixed, the one the advisor uses): no edge, kept (it holds back the model's
                      # habit of putting 5-6 cards back, which self-play against itself cannot judge)
HAND_FIXED_FROM = 27  # hand models before gen 27 were fitted on games with Beast at willpower 5 (data bug)


def hand_model_for(model4_name):
    """The opening-hand model fitted alongside that four-deck model
    (mull_hand_gNN.json beside best_gNN.npz), else the latest one.
    A paired model fitted before HAND_FIXED_FROM gives way to the latest one."""
    import re
    d, f = os.path.split(model4_name or "")
    m = re.match(r"best_g(\d+)\.npz$", f)
    if m and int(m.group(1)) < HAND_FIXED_FROM:
        m = None
    p = os.path.join(ROOT, d, f"mull_hand_g{m.group(1)}.json") if m else None
    if not p or not os.path.exists(p):
        p = os.path.join(ROOT, "checkpoints", "mull_hand.json")
    if p not in _HANDS:
        from mull_hand import HandModel
        _HANDS[p] = HandModel.load(p)
    return _HANDS[p]


def model4_path():
    f = os.path.join(ROOT, "checkpoints", "current4.txt")
    if os.path.exists(f):
        p = open(f).read().split()[0]
        if os.path.exists(os.path.join(ROOT, p)):
            return p
    f = os.path.join(ROOT, "analysis", "four_state.json")
    if os.path.exists(f):
        p = (json.load(open(f)) or {}).get("best")
        if p and os.path.exists(os.path.join(ROOT, p)):
            return p
    return "heuristic"


def get_model4(path=None):
    path = path or model4_path()
    if path not in _MODELS:
        _MODELS[path] = HeuristicModel4() if path == "heuristic" else Model4.load(os.path.join(ROOT, path))
    return path, _MODELS[path]


def is_v2(sides):
    """ES vs RS: the ES/RS models of the earlier loops."""
    return sorted(sides) == ["ES", "RS"]


class Advisor:
    def __init__(self, search="8,4,3,0", model=None, seed=None, model4=None):
        self.search = tuple(int(x) for x in search.split(","))
        self.model_name, self.model = get_model(model)
        self.model4_name, self.model4 = get_model4(model4)
        self.rng = random.Random(seed)
        self.last = None            # last plan given: ((game, turn), steps)
        self.forced = {}            # a choice duels.ink would not let me decline: what I chose (by pending kind)
        self.cache = {}             # answers already given (same prompt / same state)
        self.opp_hint = None        # the opponent's deck before any of its cards is seen
        self.hint_game = None
        self.inks = {}              # deck colours seen in this game (duels.ink can later show fewer)

    # -------------------------------------------------------------- entry
    def advise(self, state, opp_deck=None):
        t0 = time.time()
        st = C.compact(state)
        if st.get("id") != self.hint_game:      # the hint is for one game
            self.opp_hint, self.hint_game, self.inks = None, st.get("id"), {}
        self.keep_inks(st)
        self.keep_reveal(st)
        if opp_deck:
            self.opp_hint = C.deck_hint(opp_deck)
        conv = C.to_engine(st, seed=self.rng.randrange(1 << 30), opp_hint=self.opp_hint)
        g, pm = conv.g, conv.me
        me = g.P[pm]
        self.v2 = is_v2((me.side, g.P[1 - pm].side))
        head = {"model": self.model_name if self.v2 else self.model4_name, "my_side": me.side,
                "opp_side": C.proxy4.label(g.P[1 - pm].side),
                "opp_colors": C.opp_colors(st),
                "score": f"自分 {me.lore} - 相手 {g.P[1 - pm].lore}",
                "warnings": conv.warnings}
        if head["opp_colors"]:
            seen = [k for k in C.opp_seen_keys(st)]
            head["opp_archetypes"] = [{"deck": C.proxy4.label(s), "p": round(p, 2)}
                                      for s, p in C.proxy4.archetype_odds(seen, head["opp_colors"])[:3]]
        px = sorted({c.key for p in g.P for c in p.chars + p.items + p.locs if C.DEFS[c.key].proxy}
                    | {k for p in g.P for k in p.discard if C.DEFS[k].proxy}
                    | {k for k in me.hand if C.DEFS[k].proxy})
        if px:
            head["proxy_cards"] = [C.DEFS[k].jp for k in px]
            head["warnings"] = list(conv.warnings) + [
                "知らないカードは代理カード（コスト・数値・キーワードだけ、効果は計算に入れていない）として扱っています。"
                "効果の大きいカードには注意してください"]
        if g.winner is not None:
            return {**head, "kind": "over", "say": "試合は終わっています。"}
        if st.get("status") == "mulligan":
            return {**head, **self.mulligan(st, conv)}
        if self.cache.get("game") != st.get("id"):
            self.cache = {"game": st.get("id")}
        prompts = [p for p in st.get("prompts") or [] if p.get("player") in (None, st.get("viewingAs"))]
        if prompts:
            # the trigger stays listed while its own choices (pay ink?, which card,
            # which target) are asked: answer those first
            # (the newest is last: duels.ink adds a prompt at the end of the list)
            subs = [p for p in prompts if p.get("type") != "select_trigger"]
            pr = subs[-1] if subs else prompts[-1]
            # a trigger prompt keeps its id while its triggers resolve one by one
            ck = ("p", pr.get("id"), pr.get("type"), pr.get("message"), pr.get("resolvingTriggerId"),
                  tuple(t.get("id") for t in pr.get("triggers") or []))
            if pr.get("id") and ck in self.cache:
                return {**head, **self.cache[ck], "repeat": True}
            out = self.prompt(st, conv, pr)
            self.cache[ck] = out
            return {**head, **out}
        if g.active != pm:
            return {**head, "kind": "wait", "say": "相手の手番です。自分の手番か、選択（誘発など）が来たら呼んでください。"}
        ck = ("t", st.get("stateVersion"))
        if st.get("stateVersion") is not None and ck in self.cache:   # same state asked again: same answer
            return {**head, **self.cache[ck], "repeat": True}
        out = self.turn(st, conv)
        out["mismatch"] = [x for x in C.check(st, self.opp_hint) if "deck list" not in x]
        out["sec"] = round(time.time() - t0, 2)
        self.cache[ck] = out
        return {**head, **out}

    def keep_inks(self, st):
        """The deck colours of this game: duels.ink can show them late (not at the
        mulligan) or later show only one (after a card is revealed). Keep the
        fullest list seen in this game."""
        inks = st.setdefault("inks", {})
        for who in ("me", "opp"):
            c = [x for x in (inks.get(who) or []) if x]
            if len(c) > len(self.inks.get(who) or []):
                self.inks[who] = c
            inks[who] = self.inks.get(who)

    @staticmethod
    def opp_public(st):
        """The opponent's cards everyone can see (ids, with repeats): in play, under, inkwell, discard."""
        o = st.get("opp") or {}
        out = []
        for z in ("field", "items", "locations", "inkwell", "discard"):
            for x in o.get(z) or []:
                if isinstance(x, dict):
                    if x.get("d"):
                        out.append(x["d"])
                    out += [u.get("d") if isinstance(u, dict) else u for u in x.get("u") or [] if u]
        return out

    def keep_reveal(self, st):
        """The opponent's cards known to be in its hand, kept for the rest of the game:
        - a reveal (Diablo - Maleficent's Spy, Ursula): duels.ink shows the hand only while
          it is on screen;
        - a card returned from play to the hand (bounce): it left play, did not go to the
          discard, the inkwell or under another card, and the hand grew.
        A known card is dropped once it appears again (in play, inkwell, discard). A card
        inked face down can't be told apart: it is kept (capped by the hand size)."""
        o = st.get("opp")
        if not isinstance(o, dict):
            return
        if st.get("id") != getattr(self, "reveal_game", None):
            self.reveal_game, self.reveal, self.reveal_pub = st.get("id"), [], None
            self.reveal_board, self.reveal_n = {}, None
        pub = self.opp_public(st)
        board = {x["i"]: x["d"] for z in ("field", "items", "locations")
                 for x in o.get(z) or [] if isinstance(x, dict) and x.get("i") and x.get("d")}
        n = int(o.get("handCount") or 0)
        rh = [d for d in o.get("revealedHand") or [] if d]
        known = list(self.reveal)
        if self.reveal_pub is not None:
            new = list(pub)
            for d in self.reveal_pub:       # cards made public since the last state
                if d in new:
                    new.remove(d)
            for d in new:
                if d in known:
                    known.remove(d)
            # cards that left every public zone (play, under, discard): back to the hand
            # (a bounce, a card returned from the discard)
            gone = list(self.reveal_pub)
            for d in pub:
                if d in gone:
                    gone.remove(d)
            if gone and self.reveal_n is not None and n - self.reveal_n >= len(gone):
                known += gone
        if rh:
            known = list(rh)
        self.reveal, self.reveal_pub, self.reveal_board, self.reveal_n = known, list(pub), board, n
        if known and n and not rh:
            o["revealedHand"] = known[:n]

    def agent(self, w, k, d, ow):
        if self.v2:
            return SearchAgent2(self.model, w, k, d, opp_width=ow, rng=self.rng)
        return SearchAgent4(self.model4, w, k, d, opp_width=ow, rng=self.rng)

    # ----------------------------------------------------------- mulligan
    def mulligan(self, st, conv):
        g, pm = conv.g, conv.me
        side = g.P[pm].side
        hand = list(g.P[pm].hand)
        first = g.first == pm
        cands = mull_candidates(hand)
        shown, sub, hm = None, {}, None
        if self.v2:
            q = self.model.mnets[side].predict([mull_feat(side, hand, c, first) for c in cands])
        else:
            # Four-deck matchups: the opening-hand model's value plus, weighted (HUMAN_LAM), how
            # likely human players are to make that choice: per-card put-back rates from the
            # kamishow games of 13 players (human_mull.py). On held-out games this matched their
            # choice more often (ES 20% -> 37%) for under one point of the model's value.
            # Earlier rule-based versions (mull_guide.py) forced back cards the players keep
            # (Mike and Willow in AE) and, kept strict, lost 45.3% over 800 AI games.
            hm = hand_model_for(self.model4_name)
            if side in hm.p:
                from human_mull import human_prior
                from mull_hand import opp_mix_of
                # a card outside the deck list (the player's own list differs: a stand-in card)
                # goes to the opening-hand model as the list's card closest to it
                sub = stand_ins(side, hand)
                mhand = [sub.get(i, k) for i, k in enumerate(hand)]
                res = hm.mulligan(side, mhand, opp_mix_of(g.P[1 - pm].side), first, samples=256,
                                  rng=random.Random(0))
                hp = human_prior()
                score = [v + (HUMAN_LAM * hp.loglik(side, mhand, p, first) / len(hand) if hp else 0.0)
                         for v, p in res]
                cands = [sorted(unsub(p, hand, mhand)) for _, p in res]
                if sub:
                    shown_sub = "、".join(f"{C.jp(hand[i])}→{C.jp(x)}" for i, x in sub.items())
                q = np.asarray(score)
                shown = np.asarray([v for v, _ in res])     # the model's value, for the alternatives
            else:
                q = np.asarray(self.model4.mull_values(side, g.P[1 - pm].side, hand, cands, first))
        order = list(np.argsort(-q))
        best = cands[order[0]]
        ids = C.HandIds(conv)
        put = [{"card": C.label(k), "instanceId": ids.take(k)} for k in best]
        if shown is None:
            shown = q
        alts = [{"put_back": [C.jp(k) for k in cands[j]], "win": round(float(shown[j]), 3)} for j in order[:3]]
        mull = st.get("mull") or {}
        say = ("手札をキープ" if not best else
               "戻す: " + "、".join(C.jp(k) for k in best) + f"（{len(best)}枚）")
        top = int(np.argmax(shown))
        if top != order[0]:
            # the human habit term (HUMAN_LAM) outweighed a small gap in the model's value
            other = "、".join(C.jp(k) for k in cands[top]) or "なし（キープ）"
            say += (f"。見込みだけなら「戻す: {other}」が {float(shown[top] - shown[order[0]]):.3f} 高いが、"
                    "差が小さいので、人がよく選ぶ戻し方に近いこちらを採った")
        if not self.v2 and side in hm.p and sub:
            say += f"。デッキリストに無い札は、近い札とみなして計算した（{shown_sub}）"
        return {"kind": "mulligan", "first": first, "say": say, "put_back": put,
                "duels": {"type": "MULLIGAN", "selectedCardIds": [p["instanceId"] for p in put]},
                "alternatives": alts, "how": "戻す札を1枚ずつクリック →「カードN枚を入れ替える」（なければ「手札をキープ」）",
                "mulligan_state": mull}

    # --------------------------------------------------------------- turn
    def turn(self, st, conv):
        g, pm = conv.g, conv.me
        w, k, d, ow = self.search
        ag = self.agent(w, k, d, ow)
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
        """A choice duels.ink asks of me: a trigger (resolve or decline),
        paying ink (boolean), a card (select_card) or a target (select_target)."""
        ptype = pr.get("type")
        trig = (pr.get("triggers") or [{}])[0]
        g, pm = conv.g, conv.me
        src_i = trig.get("sourceCardInstanceId") or pr.get("sourceCardInstanceId")
        key = conv.iid2key.get(src_i)
        if key is None:
            src = trig.get("sourceCardId") or pr.get("sourceCardId")
            name = trig.get("sourceCardName") or pr.get("sourceCardName")
            try:
                key = C.card_key(src, name, st.get("names")) if (src or name) else None
            except C.UnsupportedCard:
                key = None
        abil = (pr.get("sourceAbility") or trig.get("abilityName") or "").upper()
        key = key or ABILITY.get(abil) or ACTION_ABILITY.get(abil)
        base = {"kind": "prompt", "prompt_type": ptype, "source": C.label(key) if key else trig.get("sourceCardName")}
        valid = [v for v in (pr.get("validTargets") or pr.get("cardInstanceIds") or [])
                 if v not in set(pr.get("nonSelectableCardIds") or [])]
        vkey = {v: conv.iid2key.get(v) for v in valid}
        plan = self.last[1] if self.last and self.last[0] == (st.get("id"), st.get("turnNumber")) else []
        kind = PENDING.get(key)
        hand_iids = {i for v in conv.hand_iids.values() for i in v}
        if key in DRAW_DISCARD and valid and all(v in hand_iids for v in valid):
            kind = "discard"

        def yes_no(s, field):
            s.setdefault("_used", []).append(field)
            ans = s["answer"]
            if ans == "decline":
                s["_used"] += ["trigger", "bool", "target", "location", "song"]
            word = {"trigger": ("解決", "断る"), "bool": ("はい（払う）", "いいえ")}[field][ans == "decline"]
            return {**base, "say": f"{word}（{s['prompt']}: {s['choice']}）", "answer": ans, "from_plan": True}

        if ptype == "select_numeric":
            return self._numeric(base, st, pr, plan, kind)
        if ptype == "select_trigger" and pr.get("resolvingTriggerId") and not valid:
            # its own choice (if any) has been answered: the opponent's part of it
            # or the screen is still going
            return {**base, "say": "誘発を処理中です（相手の選択か画面の動きを待っています）。"
                                   "数秒待って局面を取り直し、もう一度呼んでください。", "answer": "wait"}
        # a card in my deck that duels.ink shows but does not name (Scrooge's FORTUNE HUNTER:
        # an item from the top 4): the items of my deck in order of value
        if ptype == "select_card" and (key == "scrooge" or abil == "FORTUNE HUNTER"):
            return self._item_from_top(base, conv, valid, pr)
        # cards in my deck (a search): duels.ink gives their ids but not what they are,
        # so the answer names the card (the screen shows it: img alt = English name)
        blind = bool(valid) and not any(vkey.get(v) for v in valid) and pr.get("message") == "chooseCardFromDeck"

        def by_name(k, s=None):
            if s is not None:
                s.setdefault("_used", []).extend(["target", "trigger", "bool"])
            return {**base, "say": f"デッキから選ぶ: {C.label(k)}（並んだ札のうち、英語名 {C.EN.get(k, k)} の札）→「確定」",
                    "choose_name": C.EN.get(k, k), "answer": "resolve", **({"from_plan": True} if s is not None else {})}

        # 1. this turn's plan already decided it
        if ptype in ("select_trigger", "boolean"):
            field = "trigger" if ptype == "select_trigger" else "bool"
            for s in plan:
                if s.get("op") == "選択" and kind and s.get("pending_kind") == kind and field not in s.get("_used", []):
                    return yes_no(s, field)
        if valid:
            want_loc = "location" in str(pr.get("message", "")).lower()
            fields = ("location", "target", "target2") if want_loc else ("song", "target", "target2", "location")
            cands = [s for s in plan if s.get("op") in ("プレイ", "歌う", "選択", "起動", "プレイ（別コスト）")]
            cands.sort(key=lambda s: 0 if (src_i and s.get("cardInstanceId") == src_i)
                       or (kind and s.get("pending_kind") == kind) else 1)
            for s in cands:
                used = s.setdefault("_used", [])
                for f in fields:
                    if f in used or f + "Key" not in s:
                        continue
                    iid, k = s.get(f + "InstanceId"), s.get(f + "Key")
                    if blind and f == "target" and k is not None and s.get("pending_kind") == kind:
                        return by_name(k, s)
                    pick = iid if iid in valid else None
                    if pick is None and k is not None:
                        same = [v for v in valid if vkey.get(v) == k]
                        pick = same[0] if same else None
                    if pick is not None:
                        used.append(f)
                        if s.get("op") == "選択":
                            used += ["trigger", "bool"]
                        return {**base, "say": f"選ぶ: {s.get(f)}（{pick}）", "choose": pick, "answer": "resolve",
                                "from_plan": True}
        # 2. decided by the engine's own rule
        if key in AUTO and ptype == "select_trigger":
            deck = len(g.P[pm].deck)
            ok = deck > 6 if key in ("diablo_herald", "pawpsicle") else True
            return {**base, "say": ("解決" if ok else "断る") + f"（{AUTO[key]}）",
                    "answer": "resolve" if ok else "decline"}
        if key == "ursula_dec" and valid:        # the opponent discards a song: Be Prepared if offered
            if not any(vkey.get(v) for v in valid):   # the opponent's hand ids are not mapped: use the revealed hand
                rh = [C.card_key(d, None, st.get("names")) for d in ((st.get("opp") or {}).get("revealedHand") or []) if d]
                rs = sorted({k for k in rh if k in C.DEFS and C.DEFS[k].song},
                            key=lambda k: -C.DEFS[k].cost)
                if len(rs) == 1 or (len(valid) == 1 and rs):
                    vkey = {**vkey, **{v: rs[0] for v in valid}}
                elif rs:
                    return {**base, "say": "選ぶ: " + " > ".join(C.label(k) for k in
                            sorted(rs, key=lambda k: (k != "be_prepared", -C.DEFS[k].cost))),
                            "answer": "resolve"}
            songs = sorted((v for v in valid if vkey.get(v) in C.DEFS),
                           key=lambda v: -C.DEFS[vkey[v]].cost)       # else the costliest song
            bp = [v for v in valid if vkey.get(v) == "be_prepared"] or songs or valid
            return {**base, "say": f"選ぶ: {C.label(vkey[bp[0]]) if vkey.get(bp[0]) else bp[0]}", "choose": bp[0],
                    "answer": "resolve"}
        # 3. a choice the AI makes now: search with the decision pending
        if kind and g.active == pm:
            pd = {"kind": kind}
            if kind in PENDING_UID:
                pd["uid"] = conv.iid2uid.get(src_i) or next(
                    (c.uid for c in g.P[pm].chars + g.P[pm].items + g.P[pm].locs if c.key == key), None)
            if kind == "search":                 # Nani: the cards looked at, if duels.ink names them
                pd["f"] = "char2"
                pd["cards"] = [vkey[v] for v in valid if vkey.get(v)]
                if not pd["cards"]:
                    return self._fallback(base, pr, trig, valid)
            if key == "ursula_all":
                songs = [vkey[v] for v in valid if vkey.get(v) and C.DEFS[vkey[v]].song]
                if not songs:
                    songs = [k for k in g.P[pm].discard if C.DEFS[k].song]
                if not songs:
                    return self._fallback(base, pr, trig, valid)
                pd["song"] = songs[0]
            if key == "max_goof" and ptype == "select_card":
                g.P[pm].ink_ready += 1           # the ink was paid before this choice
            if key == "finnick" and ptype in ("select_card", "select_target"):
                g.P[pm].ink_ready += 2           # (assumed) the 2 ink was paid before the target
            g.pending = [pd]
            try:
                ag = self.agent(*self.search[:3], self.search[3])
                _, _, path = ag.evaluate_plans(g, pm)[0]
                info = C.step_info(g, conv, path[0][1], C.HandIds(conv))
            except Exception as e:     # noqa: BLE001
                out = self._fallback(base, pr, trig, valid)
                out["say"] = f"判断できませんでした（{type(e).__name__}: {e}）。" + out["say"]
                return out
            out = {**base, "say": f"{info.get('prompt')}: {info.get('choice')}", "answer": info.get("answer")}
            if valid and info.get("answer") == "decline" and pr.get("required") and (pr.get("minSelect") or 1) >= 1:
                # duels.ink does not let me decline this one (Rapunzel's GLEAM AND GLOW with no damage
                # anywhere): choose the candidate where the effect does least harm
                pick = self._forced_pick(conv, kind, st, src_i, valid)
                self.forced[kind] = pick
                k = vkey.get(pick)
                return {**base, "say": f"選ぶ: {C.label(k) if k else pick}（{pick}）。AIは断りたいが断れない選択なので、"
                                       "効果の一番小さい候補", "choose": pick, "answer": "resolve"}
            if valid and info.get("answer") == "resolve":
                pick = info.get("targetInstanceId") if info.get("targetInstanceId") in valid else None
                if pick is None and info.get("targetKey"):
                    same = [v for v in valid if vkey.get(v) == info["targetKey"]]
                    pick = same[0] if same else None
                if pick is None and key == "ursula_all":
                    same = [v for v in valid if vkey.get(v) == pd["song"]]
                    pick = same[0] if same else None
                if pick is not None:
                    out.update(choose=pick, say=f"選ぶ: {C.label(vkey[pick]) if vkey.get(pick) else pick}（{pick}）")
                elif blind and info.get("targetKey"):
                    return by_name(info["targetKey"])
            if ptype == "boolean":
                out["say"] = ("はい（払う）" if out["answer"] == "resolve" else "いいえ") + f"（{out['say']}）"
            return out
        # 4. a card of my hand to discard that no rule above covered (a stand-in's
        #    effect, or one on the opponent's turn): the one I lose least by
        if (ptype == "select_card" and pr.get("message") == "chooseCardToDiscard" and len(valid) > 1
                and all(v in hand_iids for v in valid)):
            pick = self._discard_pick(conv, valid)
            if pick is not None:
                k = vkey.get(pick)
                return {**base, "say": f"捨てる: {C.label(k) if k else pick}（{pick}）。手札から1枚ずつ抜いて比べ、"
                                       "一番損の小さい札", "choose": pick, "answer": "resolve"}
        # 5. an action's target the plan did not cover (a song sung again, a
        #    deviation from the plan): try the effect on each candidate
        if valid and key is not None and ptype == "select_target":
            try:
                pick = self._effect_pick(conv, key, valid)
            except Exception:    # noqa: BLE001
                pick = None
            if pick is not None:
                k = conv.iid2key.get(pick)
                return {**base, "say": f"選ぶ: {C.label(k) if k else pick}（{pick}）。効果を候補ごとに試して一番よいもの",
                        "choose": pick, "answer": "resolve"}
        return self._fallback(base, pr, trig, valid, conv, src_i)

    def _effect_pick(self, conv, key, valid):
        """The candidate whose target makes action `key`'s effect best for me
        by the value net (None if the engine cannot play it on each one)."""
        g, pm = conv.g, conv.me
        d = C.DEFS.get(key)
        if d is None or d.type != "action" or d.proxy or len(valid) < 2:
            return None
        uids = {v: conv.iid2uid.get(v) for v in valid}
        if any(u is None for u in uids.values()):
            return None
        me = g.P[pm]
        if key == "teeth":
            return self._teeth_pick(g, pm, valid, uids)
        states, keep = [], []
        for v in valid:
            u = uids[v]
            # the target as one card; else (as Touch the Sky) a pair of my
            # character and my location, with the other half each way it can be
            shapes = [u]
            if any(x.uid == u for x in me.chars):
                shapes += [(u, l.uid) for l in me.locs]
            if any(x.uid == u for x in me.locs):
                shapes += [(x.uid, u) for x in me.chars]
            for t in shapes:
                c = g.clone()
                c.pending = []
                try:
                    c._resolve_action(pm, key, t)
                except Exception:    # noqa: BLE001  (a target shape this action does not take)
                    continue
                c.pending = []
                states.append(c)
                keep.append(v)
                if t == u:           # the one-card shape worked: no pairs to try
                    break
        if len(set(keep)) < 2:
            return None
        val = (self.model if self.v2 else self.model4).values(g.P[pm].side, pm, states)
        return keep[int(np.argmax(val))]

    def _teeth_pick(self, g, pm, valid, uids):
        """Teeth and Ambitions comes as two prompts: first my character that
        takes 2 damage (judged with the best second target after it), then
        "another character" that takes 2 (my payer's 2 damage is already on
        the board by then)."""
        mine = {x.uid for x in g.P[pm].chars}
        first = all(uids[v] in mine for v in valid)
        opp = [c.uid for c in g.targetable_opp_chars(pm)]
        states, keep = [], []
        for v in valid:
            hits = [(uids[v], t) for t in opp] if first and opp else [(uids[v],)]
            for h in hits:
                c = g.clone()
                c.pending = []
                for u in h:
                    c.damage(u, 2)
                c.state_check()
                c.pending = []
                states.append(c)
                keep.append(v)
        if len(set(keep)) < 2:
            return None
        val = (self.model if self.v2 else self.model4).values(g.P[pm].side, pm, states)
        best = {}
        for v, x in zip(keep, val):
            best[v] = max(best.get(v, -1e9), float(x))
        return max(best, key=best.get)

    def _values(self, g, pm, states):
        return (self.model if self.v2 else self.model4).values(g.P[pm].side, pm, states)

    def _discard_pick(self, conv, valid):
        """The card of my hand whose discard leaves me best off by the value net."""
        g, pm = conv.g, conv.me
        keys = [conv.iid2key.get(v) for v in valid]
        if any(k is None or k not in g.P[pm].hand for k in keys):
            return None
        uniq = list(dict.fromkeys(keys))
        if len(uniq) < 2:
            return valid[0]
        states = []
        for k in uniq:
            c = g.clone()
            c.pending = []
            c.P[pm].hand.remove(k)
            c.P[pm].discard.append(k)
            states.append(c)
        best = uniq[int(np.argmax(self._values(g, pm, states)))]
        return valid[keys.index(best)]

    def _item_from_top(self, base, conv, valid, pr):
        """FORTUNE HUNTER: duels.ink shows the top 4 but does not say what they
        are, so rank every item still in my deck by the value of having it in
        hand, and name them: take the first of these that is offered."""
        if not valid:
            return {**base, "say": "選べるアイテムがありません →「スキップ」（残りはデッキの下へ。並べる順は気にしなくてよい）",
                    "answer": "decline"}
        g, pm = conv.g, conv.me
        me = g.P[pm]
        items = sorted({k for k in me.deck if k in C.DEFS and C.DEFS[k].type == "item"})
        if not items:
            return self._fallback(base, pr, {}, valid)
        states = []
        for k in items:
            c = g.clone()
            c.pending = []
            c.P[pm].deck.remove(k)
            c.P[pm].hand.append(k)
            states.append(c)
        val = self._values(g, pm, states)
        order = [items[i] for i in np.argsort(-np.asarray(val))]
        one = len(valid) == 1
        return {**base, "say": ("選べる札は1枚: それを選ぶ" if one else
                                "選ぶ: " + " > ".join(C.label(k) for k in order) + "（並んだ札のうち、左に挙げたものほど優先）")
                               + " →「確定」。残りはデッキの下へ（並べる順は気にしなくてよい）",
                "choose_names": [C.EN.get(k, k) for k in order], "answer": "resolve",
                **({"choose": valid[0]} if one else {})}

    def _forced_pick(self, conv, kind, st, src_i, valid):
        if kind == "rapunzel":     # the most damage to remove (none: any character, it removes 0)
            dmg = {c.get("i"): c.get("dmg", 0) for c in (st.get("me") or {}).get("field") or []}
            return max(valid, key=lambda v: dmg.get(v, 0))
        try:
            pick = self._guess(conv, src_i, valid)
        except Exception:    # noqa: BLE001  (a guess only)
            pick = None
        return pick if pick is not None else valid[0]

    def _numeric(self, base, st, pr, plan, kind):
        """A number to choose (select_numeric). Rapunzel: the engine removes all
        the damage it can (up to 3) from the character chosen just before."""
        prm = pr.get("params") or {}
        lo = pr.get("min", prm.get("min", 0))
        hi = pr.get("max", prm.get("max"))
        n, why = (hi if hi is not None else pr.get("defaultValue", lo)), "最大"
        if kind == "rapunzel":
            dmg = {c.get("i"): c.get("dmg", 0) for c in (st.get("me") or {}).get("field") or []}
            iid = next((s.get("targetInstanceId") for s in plan
                        if s.get("pending_kind") == "rapunzel" and s.get("targetInstanceId") in dmg), None)
            if iid is None and self.forced.get("rapunzel") in dmg:
                iid = self.forced["rapunzel"]
            if iid is not None and hi is not None:
                n = min(hi, dmg[iid])
            why = "取り除けるだけ取り除き、その数だけ引く"
        return {**base, "say": f"数を選ぶ: {n}（{why}）→「確定」", "number": n, "answer": "resolve"}

    def _guess(self, conv, src_i, valid):
        """A choice whose effect the engine does not know (a stand-in's, or
        an ability it does not model): when every candidate is a card in play
        on one side, the candidate whose removal leaves me best off by the
        value net. For my cards that is the one I lose least by; for the
        opponent's, the one it hurts most to lose. None if it cannot say
        (my own card's effect on my cards may be a good one)."""
        g, pm = conv.g, conv.me
        if self.v2 or len(valid) < 2:
            return None
        uids = {v: conv.iid2uid.get(v) for v in valid}
        if any(u is None for u in uids.values()):
            return None
        owners = {g.owner_of(u) for u in uids.values()}
        if len(owners) != 1 or None in owners:
            return None
        src_owner = g.owner_of(conv.iid2uid[src_i]) if src_i in conv.iid2uid else None
        if owners == {pm} and src_owner == pm:
            return None
        states = []
        for v in valid:
            c = g.clone()
            c.pending = []
            c.banish(uids[v])
            states.append(c)
        val = self.model4.values(g.P[pm].side, pm, states)
        return valid[int(np.argmax(val))]

    def _fallback(self, base, pr, trig, valid, conv=None, src_i=None):
        required = trig.get("optional") is False or pr.get("required")
        ptype = pr.get("type")
        if ptype == "order_cards":
            # the rest of a look-at-the-top (Scrooge's FORTUNE HUNTER) to the bottom of the deck:
            # the order there almost never comes back into the game
            return {**base, "say": "並べる順は気にしなくてよい →「順番を確定」", "answer": "resolve"}
        if ptype == "boolean" and pr.get("recommendedChoice") in ("yes", "no"):
            # a yes/no the engine does not model (Mike's FIND A FRIEND: the revealed
            # character to my hand?): the choice duels.ink recommends
            yes = pr["recommendedChoice"] == "yes"
            lab = pr.get("yesLabel" if yes else "noLabel")
            word = LABELS.get(lab, lab) or ("はい" if yes else "いいえ")
            return {**base, "say": f"{word}（duels.ink のおすすめどおり）", "answer": "resolve" if yes else "decline"}
        if ptype == "select_trigger" and not valid:
            trigs = pr.get("triggers") or [trig]
            if all(t.get("optional") is False for t in trigs):
                more = "（必須の誘発が並んでいる: 上から順に。「すべて解決」でもよい）" if len(trigs) > 1 else "（必須の誘発）"
                return {**base, "say": "解決" + more, "answer": "resolve"}
        if valid and len(valid) == 1:
            return {**base, "say": f"候補は1つだけ: それを選ぶ（{valid[0]}）", "choose": valid[0], "answer": "resolve"}
        pick = None
        if conv is not None and valid:
            try:
                pick = self._guess(conv, src_i, valid)
            except Exception:    # noqa: BLE001  (a guess only)
                pick = None
        if pick is not None:
            k = conv.iid2key.get(pick)
            name = C.label(k) if k else pick
            return {**base, "say": f"選ぶ: {name}（{pick}）。効果を計算できない選択なので、"
                                   "その札が場から消えたと仮定して一番損の小さい候補（推定）",
                    "choose": pick, "answer": "resolve", "guess": True}
        if required:
            return {**base, "say": "必須の選択です。光っている候補から選んでください（AIの対応外）。", "answer": "manual"}
        return {**base, "say": "AIの対応外の選択です。解決してください。", "answer": "resolve"}

def main():
    import argparse
    ap = argparse.ArgumentParser(description="advice for one duels.ink state (JSON file)")
    ap.add_argument("state")
    ap.add_argument("--search", default="8,4,3,0")
    ap.add_argument("--opp-deck", default=None, help="ES, RS, AE or AR (before the opponent shows a card)")
    args = ap.parse_args()
    st = json.load(open(args.state, encoding="utf-8"))
    print(json.dumps(Advisor(args.search).advise(st, args.opp_deck), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
