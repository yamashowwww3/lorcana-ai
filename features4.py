"""Position features for one value net that plays any deck (version 4).

Version 2 had one input per card name of the two decks (ES, RS), so a net
knew those 39 cards only. Here a card is described by what it is and does:

* numbers and keywords: cost, inkable, type, song, S/W/L, move cost,
  evasive, ward, reckless, rush, shift, singer, sing together, ...;
* effect tags read from its rules text (Japanese, reminder text removed):
  draws (how many), returns to hand, banishes, deals damage, gains lore,
  makes the opponent lose lore, reduces costs, looks at / searches the deck,
  takes from the discard, +S / -S, restrictions, inkwell, moves, locations,
  "when played", "whenever quests", end / start of turn, activated, ...

A card never seen before gets its description from its text the same way,
so the net judges it by what it resembles.

The position is then read like features2 (the scalars are the same):
the board as slots (my 7 and the opponent's 7 characters, best first, each
with its state and its card description), locations as slots, items,
hand, deck, discards and the opponent's likely hand as sums of card
descriptions, and both deck lists (the matchup) as averages.

Only information the player can see is used: the opponent's hand, deck
order and inkwell contents are never read (cards known to be in the
opponent's hand, e.g. returned to it or revealed, are used).
"""
import re
import unicodedata

import numpy as np

import engine4 as E

KEYWORDS = ["<挑戦者>", "<ボディガード>", "<耐久>", "<サポート>", "<消散>"]
TAGS = [
    ("draw", r"(\d+)枚引|引く|引き"), ("bounce", r"手札に戻"), ("banish", r"退場させ"),
    ("damage", r"(\d+)ダメージ"), ("lore+", r"ロアを(\d+)つ得"), ("lore-", r"ロアを(\d+)つ失"),
    ("costred", r"コストの支払いは.*減"), ("look", r"デッキの上から|デッキから.*探"),
    ("recur", r"捨て札から"), ("pump", r"\+(\d+)\{S\}"), ("shrink", r"-(\d+)\{S\}"),
    ("lock", r"できない"), ("inkwell", r"インクウェル"), ("move", r"移動"), ("loc", r"ロケーション"),
    ("onplay", r"プレイしたとき"), ("onquest", r"クエストするたび"), ("endturn", r"ターン終了時"),
    ("startturn", r"ターン開始時"), ("activated", r"\}\s*[：:]|[{]E[}].*[：:]"), ("while", r"間、"),
    ("discard", r"捨て"), ("bottom", r"一番下"), ("heal", r"取り除"), ("item", r"アイテム"),
    ("opp", r"対戦相手"),
]
AMOUNT = {"draw", "damage", "lore+", "lore-", "pump", "shrink"}
N_BASE = 21 + len(KEYWORDS)
NS = N_BASE + len(TAGS)          # card description length


def card_vector(d):
    """Description of a card definition (engine4.CardDef or alike)."""
    v = np.zeros(NS, np.float32)
    v[0] = d.cost / 8
    v[1] = float(d.inkable)
    v[2 + ["char", "action", "item", "loc"].index(d.type)] = 1.0
    v[6] = float(d.song)
    v[7] = d.S / 6
    v[8] = d.W / 8
    v[9] = d.L / 4
    v[10] = d.move / 6
    v[11] = float(d.evasive)
    v[12] = float(d.ward)
    v[13] = float(d.reckless)
    v[14] = float(d.rush)
    t = unicodedata.normalize("NFKC", d.text or "")
    if d.shift is not None:
        v[15] = d.shift / 8
    elif "<変身" in t:
        v[15] = 0.25                 # shift with another cost (Diablo herald)
    v[16] = (d.singer or 0) / 8
    v[17] = (d.together or 0) / 8
    v[18] = float(d.villain)
    v[19] = float(d.royal)
    v[20] = float(d.type == "char" and d.L == 0)
    for i, kw in enumerate(KEYWORDS):
        v[21 + i] = float(kw in t)
    body = re.sub(r"[(（][^)）]*[)）]", "", t)      # no reminder text
    for i, (name, pat) in enumerate(TAGS):
        m = re.search(pat, body)
        if not m:
            continue
        x = 1.0
        if name in AMOUNT and m.groups() and m.group(1):
            x = min(4, int(m.group(1))) / 2
        v[N_BASE + i] = x
    return v


# the cards of the four decks; stand-ins (proxy4) and the environment decks' cards (envdecks4) are added by extend()
KEYS = sorted({k for s in E.SIDES for k in E.DECKS[s]})
KI = {k: i for i, k in enumerate(KEYS)}
N_BASE_KEYS = len(KEYS)
STATIC = np.stack([card_vector(E.DEFS[k]) for k in KEYS])
COST = np.array([E.DEFS[k].cost for k in KEYS])
DECK_COUNT = {s: np.bincount([KI[k] for k in v], minlength=len(KEYS)).astype(np.float32)
              for s, v in E.DECKS.items()}
DECK_DESC = {s: DECK_COUNT[s] @ STATIC / len(E.DECKS[s]) for s in E.DECKS}

DYN = 14            # state of a character in a slot
SLOTS = 7           # character slots per player
LDYN = 5            # state of a location in a slot
LSLOTS = 2
N_SCALAR = 56
NB = 7              # cost buckets 0-1, 2, 3, 4, 5, 6, 7+


def _bucket(c):
    return 0 if c <= 1 else min(6, c - 1)


COSTB = np.array([_bucket(c) for c in COST])
# a card in hand: its description and its cost bucket
HANDV = np.concatenate([STATIC, np.eye(NB, dtype=np.float32)[COSTB]], axis=1) * 0.25
INKABLE = {k: E.DEFS[k].inkable for k in KEYS}


def extend():
    """Adds the rows of cards and the decks put into engine4 after import
    (proxy4: stand-in cards, real-world deck lists). The rows of the cards
    and decks already here do not change."""
    global STATIC, COST, COSTB, HANDV
    new = [k for k in E.DEFS if k not in KI]
    if new:
        for k in new:
            KI[k] = len(KEYS)
            KEYS.append(k)
            INKABLE[k] = E.DEFS[k].inkable
        STATIC = np.concatenate([STATIC, np.stack([card_vector(E.DEFS[k]) for k in new])])
        COST = np.concatenate([COST, np.array([E.DEFS[k].cost for k in new])])
        COSTB = np.array([_bucket(c) for c in COST])
        HANDV = np.concatenate([STATIC, np.eye(NB, dtype=np.float32)[COSTB]], axis=1) * 0.25
    changed = bool(new)
    for s, v in E.DECKS.items():
        cnt = np.bincount([KI[k] for k in v], minlength=len(KEYS)).astype(np.float32)
        old = DECK_COUNT.get(s)
        if old is not None and np.array_equal(np.pad(old, (0, len(KEYS) - len(old))), cnt):
            DECK_COUNT[s] = np.pad(old, (0, len(KEYS) - len(old)))     # same list: the old summary stays
            continue
        DECK_COUNT[s] = cnt
        DECK_DESC[s] = cnt @ STATIC / len(v)
        changed = True
    if changed:
        _CACHE.clear()


_CACHE = {}
_CACHE_MAX = 200_000


def _cached(key, make):
    """Memo for the zone sums: a zone with the same cards in the same order
    gives the same float32 sum, so the features stay bit-identical."""
    v = _CACHE.get(key)
    if v is None:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.clear()
        v = _CACHE[key] = make()
    return v


def _sum_rows(table, keys, scale):
    return lambda: table[[KI[k] for k in keys]].sum(0) * scale


class Featurizer4:
    version = 4

    def __init__(self):
        o = N_SCALAR
        self.off_mch = o; o += SLOTS * (DYN + NS)
        self.off_och = o; o += SLOTS * (DYN + NS)
        self.off_mloc = o; o += LSLOTS * (LDYN + NS)
        self.off_oloc = o; o += LSLOTS * (LDYN + NS)
        self.off_mitem = o; o += 2 + NS
        self.off_oitem = o; o += 2 + NS
        self.off_hand = o; o += NS + NB + 2
        self.off_mdeck = o; o += NS
        self.off_mdisc = o; o += NS
        self.off_odisc = o; o += NS
        self.off_ohand = o; o += NS + NB + 1
        self.off_decks = o; o += 2 * NS
        self.dim = o

    # ------------------------------------------------------------------
    @staticmethod
    def _attackers(g, ai, ready_only):
        """(strength, can reach evasive) of the characters of ai that could
        challenge: now (ready_only) or on ai's next turn."""
        out = []
        for c in g.P[ai].chars:
            if ready_only and (c.exerted or not (c.dry or c.d.rush or c.rush_t)):
                continue
            s = g.strength(ai, c) - (0 if ready_only else c.tmpS)
            out.append((s, c.d.evasive or c.alert_t))
        return out

    @staticmethod
    def _killable(g, di, t, atk, protect):
        """Can one of `atk` banish (and can any reach) exerted character t of di?"""
        if not t.exerted or (protect and t.d.villain):
            return False, False
        rem = t.d.W - t.damage
        reach = kill = False
        for s, ev in atk:
            if t.d.evasive and not ev:
                continue
            reach = True
            if s >= rem:
                kill = True
                break
        return kill, reach

    def _chars(self, g, pi, f, off, my_turn, own):
        """Character slots of player pi, best first. own: pi is the viewer."""
        p = g.P[pi]
        oi = 1 - pi
        protect = any(x.key == "diablo_servant" and x.exerted for x in p.chars)
        threat_atk = self._attackers(g, oi, ready_only=False)
        now_atk = None
        rows = []
        for c in p.chars:
            s = g.strength(pi, c)
            l = 0 if c.d.reckless else g.lore_of(pi, c)
            rows.append((l, c.d.cost, c.uid, c, s, l))
        rows.sort(key=lambda r: (-r[0], -r[1], r[2]))
        opp_ex = [t for t in g.P[oi].chars if t.exerted] if (own and my_turn) else []
        opp_protect = any(x.key == "diablo_servant" and x.exerted for x in g.P[oi].chars)
        nkill = lkill = nreach = 0
        for j, (_, _, _, c, s, l) in enumerate(rows):
            kill, reach = self._killable(g, pi, c, threat_atk, protect)
            nkill += kill; lkill += l if kill else 0; nreach += reach
            if j >= SLOTS:
                continue
            can_act = c.dry or c.d.rush or c.rush_t
            can_kill_now = 0.0
            if opp_ex and not c.exerted and can_act:
                for t in opp_ex:
                    if t.d.evasive and not (c.d.evasive or c.alert_t):
                        continue
                    if opp_protect and t.d.villain:
                        continue
                    if s >= t.d.W - t.damage:
                        can_kill_now = 1.0
                        break
            b = off + j * (DYN + NS)
            f[b:b + DYN] = (
                1.0, float(c.exerted), float(can_act), c.damage / max(1, c.d.W), (c.d.W - c.damage) / 8,
                s / 6, l / 4, float(c.loc is not None), len(c.under) / 2,
                float(my_turn and own and not c.exerted and c.dry and not c.d.reckless and not c.noquest_t),
                float(kill), can_kill_now, float(c.tmpS != 0 or c.nt0 != 0 or c.nt1 != 0), float(reach))
            f[b + DYN:b + DYN + NS] = STATIC[KI[c.key]]
        return nkill, lkill, nreach

    def _locs(self, g, pi, f, off):
        p = g.P[pi]
        rows = sorted(p.locs, key=lambda l: (-l.d.cost, l.uid))
        for j, l in enumerate(rows[:LSLOTS]):
            b = off + j * (LDYN + NS)
            here = sum(1 for c in p.chars if c.loc == l.uid)
            ev = any(it.key == "balloons" and it.loc == l.uid for it in p.items)
            f[b:b + LDYN] = (1.0, l.damage / max(1, l.d.W), (l.d.W - l.damage) / 8, here / 4, float(ev))
            f[b + LDYN:b + LDYN + NS] = STATIC[KI[l.key]]

    @staticmethod
    def _items(p, f, off):
        if not p.items:
            return
        f[off] = len(p.items) / 4
        f[off + 1] = sum(1 for i in p.items if not i.exerted) / 4
        f[off + 2:off + 2 + NS] = STATIC[[KI[i.key] for i in p.items]].sum(0) * 0.25

    def __call__(self, g, pi):
        f = np.zeros(self.dim, np.float32)
        me, op = g.P[pi], g.P[1 - pi]
        oi_ = 1 - pi
        my_turn = 1.0 if g.active == pi else 0.0
        lore_of, strength = g.lore_of, g.strength

        # ---- scalars (as features2)
        my_l = op_l = 0
        my_S = op_S = my_W = op_W = my_ex = op_ex = my_small = op_small = 0
        my_atloc = op_atloc = my_ev = op_ev = 0
        for c in me.chars:
            if not c.d.reckless:
                my_l += lore_of(pi, c)
            s = strength(pi, c)
            my_S += max(0, s); my_W += c.d.W - c.damage
            my_ex += c.exerted; my_small += (s - c.tmpS) <= 2
            my_atloc += c.loc is not None; my_ev += c.d.evasive
        for c in op.chars:
            if not c.d.reckless:
                op_l += lore_of(oi_, c)
            s = strength(oi_, c)
            op_S += max(0, s); op_W += c.d.W - c.damage
            op_ex += c.exerted; op_small += (s - c.tmpS) <= 2
            op_atloc += c.loc is not None; op_ev += c.d.evasive
        my_loc = sum(lore_of(pi, l) for l in me.locs)
        op_loc = sum(lore_of(oi_, l) for l in op.locs)
        my_rem = max(0, 20 - me.lore)
        op_rem = max(0, 20 - op.lore)

        # ---- board slots (also the threat counts)
        mk_n, mk_l, mk_c = self._chars(g, pi, f, self.off_mch, my_turn, True)
        self._chars(g, oi_, f, self.off_och, my_turn, False)
        ok_n = ok_l = ok_c = 0
        if my_turn:
            atk = self._attackers(g, pi, ready_only=True)
            protect = any(x.key == "diablo_servant" and x.exerted for x in op.chars)
            for t in op.chars:
                kill, reach = self._killable(g, oi_, t, atk, protect)
                ok_n += kill; ok_c += reach
                if kill:
                    ok_l += lore_of(oi_, t)
        self._locs(g, pi, f, self.off_mloc)
        self._locs(g, oi_, f, self.off_oloc)
        self._items(me, f, self.off_mitem)
        self._items(op, f, self.off_oitem)

        # ---- my hand
        inkable = castable_now = castable_next = 0
        if me.hand:
            idx = [KI[k] for k in me.hand]
            inkable = sum(INKABLE[k] for k in me.hand)
            ink_next = me.ink + (1 if inkable else 0)
            cs = COST[idx]
            if my_turn:
                castable_now = int((cs <= me.ink_ready).sum())
            castable_next = int((cs <= ink_next).sum())
            o = self.off_hand
            hk = tuple(me.hand)
            f[o:o + NS + NB] = _cached(("h",) + hk, lambda: HANDV[idx].sum(0))
            f[o + NS + NB] = castable_now / 8
            f[o + NS + NB + 1] = castable_next / 8
        else:
            ink_next = me.ink
        # ---- my deck (I know my list), discards
        if me.deck:
            d = tuple(me.deck)
            f[self.off_mdeck:self.off_mdeck + NS] = _cached(
                ("d",) + d, lambda: STATIC[[KI[k] for k in d]].sum(0) / 50)
        if me.discard:
            d = tuple(me.discard)
            f[self.off_mdisc:self.off_mdisc + NS] = _cached(("x",) + d, _sum_rows(STATIC, d, 0.1))
        if op.discard:
            d = tuple(op.discard)
            f[self.off_odisc:self.off_odisc + NS] = _cached(("x",) + d, _sum_rows(STATIC, d, 0.1))

        # ---- the opponent's likely hand: cards known to be there, plus the
        # unseen copies of its list in proportion
        seen = []
        for z in (op.chars, op.items, op.locs):
            for c in z:
                seen.append(c.key)
                if c.under:
                    seen.extend(c.under)
        pool = len(op.hand) + len(op.deck) + op.ink - len(op.known)
        n_unk = len(op.hand) - len(op.known)
        o = self.off_ohand
        f[o:o + NS + NB] = _cached(
            ("o", op.side, pool, n_unk, tuple(seen), tuple(op.discard), tuple(op.known)),
            lambda: _likely_hand(op.side, seen, op.discard, op.known, pool, n_unk))
        f[o + NS + NB] = len(op.known) / 4
        # ---- the matchup
        f[self.off_decks:self.off_decks + NS] = DECK_DESC[me.side]
        f[self.off_decks + NS:self.off_decks + 2 * NS] = DECK_DESC[op.side]

        my_rate = my_l + my_loc
        op_rate = op_l + op_loc
        my_ttw = min(10.0, my_rem / my_rate) if my_rate > 0 else 10.0
        op_ttw = min(10.0, op_rem / op_rate) if op_rate > 0 else 10.0
        my_locW = sum(l.d.W - l.damage for l in me.locs)
        op_locW = sum(l.d.W - l.damage for l in op.locs)
        f[:N_SCALAR] = (
            me.lore / 20, op.lore / 20, (me.lore - op.lore) / 20,
            max(0, my_rem - my_l - my_loc) / 20, max(0, op_rem - op_l - op_loc) / 20,
            me.ink / 8, op.ink / 8, me.ink_ready / 8 * my_turn,
            len(me.hand) / 8, len(op.hand) / 8, len(me.deck) / 60, len(op.deck) / 60,
            g.turn / 30, my_turn, 1.0 if g.first == pi else 0.0,
            max(0, 1 + me.ink_extra - me.ink_used) * my_turn,
            float(me.lock_actions), float(me.lock_items), float(op.lock_actions), float(op.lock_items),
            my_l / 10, op_l / 10, my_loc / 4, op_loc / 4,
            len(me.chars) / 6, len(op.chars) / 6, my_ex / 6, op_ex / 6,
            my_S / 20, op_S / 20, my_W / 20, op_W / 20,
            my_small / 6, op_small / 6,
            inkable / 8, castable_now / 8, castable_next / 8, ink_next / 8,
            mk_n / 4, mk_l / 6, mk_c / 6, ok_n / 4, ok_l / 6, ok_c / 6,
            my_ttw / 10, op_ttw / 10, (op_ttw - my_ttw) / 10,
            my_atloc / 6, op_atloc / 6, my_locW / 7, op_locW / 7,
            my_ev / 6, op_ev / 6, (me.ink - op.ink) / 8,
            len(me.discard) / 30, len(op.discard) / 30,
        )
        return f


def _likely_hand(side, seen, discard, known_keys, pool, n_unk):
    """Descriptions and cost buckets of the opponent's likely hand: cards
    known to be there, plus the unseen copies of its list in proportion."""
    unseen = DECK_COUNT[side].copy()
    for k in seen:
        unseen[KI[k]] -= 1
    for k in discard:
        unseen[KI[k]] -= 1
    known = np.zeros(len(KEYS), np.float32)
    for k in known_keys:
        known[KI[k]] += 1
    unseen = np.maximum(0, unseen - known)
    exp = known.copy()
    if pool > 0 and n_unk > 0:
        exp += unseen * (n_unk / pool)
    out = np.empty(NS + NB, np.float32)
    nz = np.flatnonzero(exp)
    n = N_BASE_KEYS if (nz.size == 0 or nz[-1] < N_BASE_KEYS) else len(KEYS)   # four decks only: as before stand-ins
    out[:NS] = exp[:n] @ STATIC[:n] * 0.25
    out[NS:] = np.bincount(COSTB[:n], weights=exp[:n], minlength=NB) * 0.25
    return out


FEAT4 = Featurizer4()

# ---------------------------------------------------------------- mulligan
MULL4_DIM = NS + NB + 4 + 2 * NS


def mull_feat4(my_side, opp_side, hand, put_back, first):
    """The kept cards (descriptions and costs), how many go back, who starts,
    and the matchup (both deck lists)."""
    kept = list(hand)
    for k in put_back:
        kept.remove(k)
    f = np.zeros(MULL4_DIM, np.float32)
    if kept:
        f[:NS] = STATIC[[KI[k] for k in kept]].sum(0) * 0.25
    for k in kept:
        f[NS + _bucket(E.DEFS[k].cost)] += 0.25
    o = NS + NB
    f[o] = len(put_back) / 7
    f[o + 1] = 1.0 if first else 0.0
    f[o + 2] = sum(1 for k in kept if E.DEFS[k].inkable) / 7
    f[o + 3] = len(kept) / 7
    f[o + 4:o + 4 + NS] = DECK_DESC[my_side]
    f[o + 4 + NS:] = DECK_DESC[opp_side]
    return f


extend()
