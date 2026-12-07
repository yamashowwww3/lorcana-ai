"""Richer position features (version 2) for the value nets.

Version 1 (agent.Featurizer) mostly counts cards. Version 2 adds what a
player looks at when judging a board:

* per card on the board: exerted or ready, damage taken, at a location,
  able to act;
* threats: which exerted characters can be banished in a challenge next
  turn (and how much lore they carry), on both sides;
* the lore race: turns each player needs to reach 20 at the current rate;
* hand quality: inkable cards, cards castable now / next turn;
* what is left in my own deck (my outs);
* what the opponent probably holds: for each card of the opponent's
  (known) deck list, the expected number of copies in hand, from the
  copies not yet seen (board, discard, cards under shifted characters).

Only information the player can see is used: the opponent's hand, deck
order and inkwell contents are never read.
"""
from engine import DEFS, DECK_KEYS, DECKS

SIDES = ("ES", "RS")
PER_CARD = 5   # board slots per card name: count, exerted, damage, at location, can act


class Featurizer2:
    version = 2

    def __init__(self, side):
        self.side = side
        self.opp = "RS" if side == "ES" else "ES"
        self.mk = DECK_KEYS[side]
        self.ok = DECK_KEYS[self.opp]
        self.mi = {k: i for i, k in enumerate(self.mk)}
        self.oi = {k: i for i, k in enumerate(self.ok)}
        self.otot = {k: DECKS[self.opp].count(k) for k in self.ok}
        self.minkable = {k: DEFS[k].inkable for k in self.mk}
        self.mcost = {k: DEFS[k].cost for k in self.mk}
        nm, no = len(self.mk), len(self.ok)
        self.n_scalar = 34 + 22
        o = self.n_scalar
        self.off_hand = o; o += nm
        self.off_mdeck = o; o += nm
        self.off_mdisc = o; o += nm
        self.off_mboard = o; o += PER_CARD * nm
        self.off_oboard = o; o += PER_CARD * no
        self.off_odisc = o; o += no
        self.off_ohand = o; o += no
        self.dim = o

    # ------------------------------------------------------------------
    @staticmethod
    def _exposure(g, att_i, defn_i, attackers_ready_only):
        """Exerted characters of player defn_i that some character of att_i
        could banish in a challenge. Returns (count, lore, challengeable)."""
        A, D = g.P[att_i], g.P[defn_i]
        protect = any(x.key == "diablo_servant" and x.exerted for x in D.chars)
        atk = []
        for c in A.chars:
            if attackers_ready_only and (c.exerted or not (c.dry or c.d.rush or c.rush_t)):
                continue
            atk.append((g.strength(att_i, c) - (c.tmpS if not attackers_ready_only else 0),
                        c.d.evasive or c.alert_t))
        if not atk:
            return 0, 0, 0
        n_kill = lore_kill = n_ch = 0
        for t in D.chars:
            if not t.exerted or (protect and t.d.villain):
                continue
            rem = t.d.W - t.damage
            ok = kill = False
            for s, ev in atk:
                if t.d.evasive and not ev:
                    continue
                ok = True
                if s >= rem:
                    kill = True
                    break
            if ok:
                n_ch += 1
            if kill:
                n_kill += 1
                lore_kill += g.lore_of(defn_i, t)
        return n_kill, lore_kill, n_ch

    def __call__(self, g, pi):
        f = [0.0] * self.dim
        me, op = g.P[pi], g.P[1 - pi]
        oi_ = 1 - pi
        my_turn = 1.0 if g.active == pi else 0.0
        lore_of, strength = g.lore_of, g.strength

        # ---- version-1 scalars (kept so the old knowledge carries over)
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
        s = [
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
        ]
        # ---- new scalars
        inkable = castable_now = castable_next = 0
        has_ink_card = False
        for k in me.hand:
            if self.minkable[k]:
                inkable += 1
                has_ink_card = True
        ink_next = me.ink + (1 if has_ink_card else 0)
        for k in me.hand:
            c = self.mcost[k]
            if c <= me.ink_ready and my_turn:
                castable_now += 1
            if c <= ink_next:
                castable_next += 1
        # threats: my exerted characters the opponent can banish on its turn
        mk_n, mk_l, mk_c = self._exposure(g, oi_, pi, attackers_ready_only=False)
        # targets I can banish right now (only meaningful on my turn)
        if my_turn:
            ok_n, ok_l, ok_c = self._exposure(g, pi, oi_, attackers_ready_only=True)
        else:
            ok_n = ok_l = ok_c = 0
        my_rate = my_l + my_loc
        op_rate = op_l + op_loc
        my_ttw = min(10.0, my_rem / my_rate) if my_rate > 0 else 10.0
        op_ttw = min(10.0, op_rem / op_rate) if op_rate > 0 else 10.0
        my_locW = sum(l.d.W - l.damage for l in me.locs)
        op_locW = sum(l.d.W - l.damage for l in op.locs)
        s += [
            inkable / 8, castable_now / 8, castable_next / 8, ink_next / 8,
            mk_n / 4, mk_l / 6, mk_c / 6, ok_n / 4, ok_l / 6, ok_c / 6,
            my_ttw / 10, op_ttw / 10, (op_ttw - my_ttw) / 10,
            my_atloc / 6, op_atloc / 6, my_locW / 7, op_locW / 7,
            my_ev / 6, op_ev / 6, (me.ink - op.ink) / 8,
            len(me.discard) / 30, len(op.discard) / 30,
        ]
        f[:len(s)] = s

        # ---- per card name
        mi, oi = self.mi, self.oi
        o = self.off_hand
        for k in me.hand:
            f[o + mi[k]] += 0.25
        o = self.off_mdeck
        for k in me.deck:            # composition only (I know my own list)
            f[o + mi[k]] += 0.25
        o = self.off_mdisc
        for k in me.discard:
            f[o + mi[k]] += 0.25
        o = self.off_mboard
        for z in (me.chars, me.items, me.locs):
            for c in z:
                b = o + PER_CARD * mi[c.key]
                f[b] += 0.25
                if c.exerted:
                    f[b + 1] += 0.25
                if c.damage:
                    f[b + 2] += 0.5 * c.damage / max(1, c.d.W)
                if c.loc is not None:
                    f[b + 3] += 0.25
                if c.dry:
                    f[b + 4] += 0.25
        # opponent: board, discard, and the expected hand from unseen copies
        seen = dict.fromkeys(self.ok, 0)
        o = self.off_oboard
        for z in (op.chars, op.items, op.locs):
            for c in z:
                seen[c.key] += 1
                for u in c.under:
                    seen[u] += 1
                b = o + PER_CARD * oi[c.key]
                f[b] += 0.25
                if c.exerted:
                    f[b + 1] += 0.25
                if c.damage:
                    f[b + 2] += 0.5 * c.damage / max(1, c.d.W)
                if c.loc is not None:
                    f[b + 3] += 0.25
                if c.dry:
                    f[b + 4] += 0.25
        o = self.off_odisc
        for k in op.discard:
            seen[k] += 1
            f[o + oi[k]] += 0.25
        pool = len(op.hand) + len(op.deck) + op.ink
        if pool > 0 and op.hand:
            r = 0.5 * len(op.hand) / pool
            o = self.off_ohand
            for k in self.ok:
                u = self.otot[k] - seen[k]
                if u > 0:
                    f[o + oi[k]] = u * r
        return f


FEAT2 = {s: Featurizer2(s) for s in SIDES}
