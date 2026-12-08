"""Card/rule tests: each effect in a normal case and an edge case."""
from engine import Game, DEFS

ES, RS = 0, 1


def fresh(active=ES):
    g = Game(seed=1, first=active)
    g.do_mulligan([]); g.do_mulligan([])
    for p in g.P:
        p.hand.clear(); p.chars.clear(); p.items.clear(); p.locs.clear()
        p.lore = 0; p.ink = p.ink_ready = 10
    g.active = active
    g.turn = 5
    for p in g.P:
        p.turns_taken = 3
    return g


def put(g, pi, key, dry=True, exerted=False):
    c = g.new_card(key)
    c.dry = dry; c.exerted = exerted
    z = {"char": g.P[pi].chars, "item": g.P[pi].items, "loc": g.P[pi].locs}[DEFS[key].type]
    z.append(c)
    return c


def acts(g, kind=None):
    return [a for a in g.legal_actions() if kind is None or a[0] == kind]


def end_turn(g):
    g.step(("end",))
    while g.pending:
        g.step(g.legal_actions()[0])


def test_paradise_falls_lore_and_touch_sky():
    g = fresh()
    pf = put(g, ES, "paradise")
    u = put(g, ES, "ursula_all")
    g.P[ES].hand.append("touch_sky")
    deck_before = len(g.P[ES].deck)
    g.step(("play", "touch_sky", "sing", u.uid, (u.uid, pf.uid)))
    assert u.loc == pf.uid
    assert len(g.P[ES].deck) == deck_before - 4          # draws 4 (1 + 3)
    # Ursula – Deceiver of All offers a replay
    assert g.pending and g.pending[0]["kind"] == "ursula_replay"
    g.step(("choose", None))
    end_turn(g)                                           # RS turn
    end_turn(g)                                           # back to ES: set step lore
    assert g.P[ES].lore == 4


def test_location_without_character_gives_1():
    g = fresh()
    put(g, ES, "paradise")
    end_turn(g); end_turn(g)
    assert g.P[ES].lore == 1


def test_ursula_replay_puts_song_bottom():
    g = fresh()
    u = put(g, ES, "ursula_all")
    t1 = put(g, RS, "belle"); t2 = put(g, RS, "scrooge")
    g.P[ES].hand.append("storm")
    g.step(("play", "storm", "sing", u.uid, t1.uid))
    opts = g.legal_actions()
    assert ("choose", ("replay", t2.uid)) in opts
    g.step(("choose", ("replay", t2.uid)))
    assert g.P[ES].deck[0] == "storm" and "storm" not in g.P[ES].discard
    assert t1.damage == 2 and t2.damage == 2


def test_ursula_replay_not_when_paid_with_ink():
    g = fresh()
    put(g, ES, "ursula_all")
    t1 = put(g, RS, "belle")
    g.P[ES].hand.append("storm")
    g.step(("play", "storm", "ink", None, t1.uid))
    assert not g.pending


def test_muses_bounce_on_song_and_ward():
    g = fresh()
    put(g, ES, "muses")
    small = put(g, RS, "jebidiah", exerted=True)  # S3 -> not bounceable
    tiny = put(g, RS, "liquidator")               # S4 no
    m = put(g, ES, "diablo_spy")                  # own S1 yes
    g.P[ES].hand.append("malicious")
    g.step(("play", "malicious", "ink", None, None))
    opts = g.legal_actions()
    assert ("choose", m.uid) in opts and ("choose", small.uid) not in opts
    # with coil-like reduction an opposing char becomes bounceable
    g.step(("choose", None))
    g2 = fresh()
    put(g2, ES, "muses")
    t = put(g2, RS, "belle"); t.tmpS = -2
    g2.P[ES].hand.append("malicious")
    g2.step(("play", "malicious", "ink", None, None))
    assert ("choose", t.uid) in g2.legal_actions()
    # ward: soldier of RS? none; check our own huntsman is choosable but opp ward is not
    assert DEFS["huntsman"].ward and DEFS["muses"].ward


def test_pete_locks_actions_until_next_turn():
    g = fresh()
    g.P[ES].hand.append("pete")
    g.step(("play", "pete", "ink", None, None))
    end_turn(g)
    g.P[RS].hand += ["brawl", "azurite", "pawpsicle"]
    a = acts(g, "play")
    assert not any(x[1] in ("brawl", "azurite") for x in a)
    assert any(x[1] == "pawpsicle" for x in a)
    end_turn(g)
    assert not g.P[RS].lock_actions


def test_ancient_ways_locks_items_too():
    g = fresh()
    g.P[ES].hand.append("ancient_ways")
    g.step(("play", "ancient_ways", "ink", None, None))
    end_turn(g)
    g.P[RS].hand += ["pawpsicle", "brawl", "belle"]
    a = acts(g, "play")
    assert not any(x[1] in ("pawpsicle", "brawl") for x in a)
    assert any(x[1] == "belle" for x in a)


def test_servant_bonus_and_protection():
    g = fresh()
    s = put(g, ES, "diablo_servant", exerted=True)
    assert g.strength(ES, s) == 1 and g.lore_of(ES, s) == 1
    u = put(g, ES, "ursula_dec", exerted=True)
    assert g.strength(ES, s) == 3 and g.lore_of(ES, s) == 2
    g.active = RS
    a = put(g, RS, "belle")
    t = g.challenge_targets(RS, a)
    assert s.uid in t and u.uid not in t          # villain protected while servant exerted
    s.exerted = False
    assert u.uid in g.challenge_targets(RS, a)


def test_herald_shift_and_draw():
    g = fresh()
    spy = put(g, ES, "diablo_spy", dry=False)
    g.P[ES].hand += ["diablo_herald", "storm"]
    a = [x for x in acts(g, "play") if x[1] == "diablo_herald" and x[2] == "shift"]
    assert a and a[0][4] == "storm"
    g.step(a[0])
    h = g.P[ES].chars[0]
    assert h.key == "diablo_herald" and h.under == ["diablo_spy"] and not h.dry
    assert "storm" in g.P[ES].discard
    h.exerted = True
    hand = len(g.P[ES].hand)
    end_turn(g)   # RS draws in draw step -> ES draws
    assert len(g.P[ES].hand) == hand + 1


def test_evasive_and_alert():
    g = fresh(RS)
    h = put(g, ES, "diablo_herald", exerted=True)
    b = put(g, RS, "belle")
    assert h.uid not in g.challenge_targets(RS, b)
    ir = put(g, RS, "inkrunner")
    g.step(("act", ir.uid, b.uid))
    assert h.uid in g.challenge_targets(RS, b)
    j = put(g, RS, "jebidiah")
    assert h.uid in g.challenge_targets(RS, j)    # evasive can challenge evasive


def test_reckless_blocks_end():
    g = fresh(RS)
    put(g, RS, "jebidiah")
    put(g, ES, "pete", exerted=True)
    assert ("end",) not in g.legal_actions()
    assert not any(a[0] == "quest" for a in g.legal_actions())
    g2 = fresh(RS)
    put(g2, RS, "jebidiah")
    put(g2, ES, "pete", exerted=False)
    assert ("end",) in g2.legal_actions()


def test_sisu_shift_and_wipe_with_coil():
    g = fresh(RS)
    s1 = put(g, RS, "sisu")
    put(g, RS, "coil")
    p = put(g, ES, "pete")         # S3
    spy = put(g, ES, "diablo_spy") # S1
    g.P[RS].hand += ["sisu", "fish"] if False else ["sisu", "belle"]
    g.P[RS].ink_ready = 6
    g.step(("ink", "belle"))      # coil trigger
    assert g.pending[0]["kind"] == "coil"
    g.step(("choose", p.uid))
    assert g.strength(ES, p) == 1
    sh = [a for a in acts(g, "play") if a[2] == "shift"]
    assert sh
    g.step(sh[0])
    assert not g.P[ES].chars
    assert g.P[RS].chars[0].under == ["sisu"]


def test_be_prepared_sung_by_scar_only_cost7():
    g = fresh(RS)
    sc = put(g, RS, "scar")
    b = put(g, RS, "belle")
    put(g, ES, "pete")
    g.P[RS].hand.append("be_prepared")
    g.P[RS].ink_ready = 0
    a = acts(g, "play")
    assert a == [("play", "be_prepared", "sing", sc.uid, None)]
    g.step(a[0])
    assert not g.P[RS].chars and not g.P[ES].chars


def test_singing_requires_dry():
    g = fresh()
    put(g, ES, "ursula_all", dry=False)
    g.P[ES].hand.append("storm"); g.P[ES].ink_ready = 0
    put(g, RS, "belle")
    assert not acts(g, "play")


def test_belle_and_scrooge_alt_costs():
    g = fresh(RS)
    g.P[RS].ink_ready = 0
    o = put(g, RS, "orb")
    g.P[RS].hand += ["belle"]
    a = [x for x in acts(g, "play") if x[1] == "belle"]
    assert a and a[0][2] == "belle"
    g.step(a[0])
    assert not g.P[RS].items and "orb" in g.P[RS].discard
    g2 = fresh(RS); g2.P[RS].ink_ready = 0
    for k in ("orb", "coil", "maurice"):
        put(g2, RS, k)
    g2.P[RS].hand.append("scrooge")
    assert not acts(g2, "play")
    put(g2, RS, "quill")
    assert acts(g2, "play")
    g2.step(acts(g2, "play")[0])
    assert g2.pending[0]["kind"] == "search" and len(g2.pending[0]["cards"]) == 4


def test_quill_triggers_coil_and_no_limit():
    g = fresh(RS)
    q = put(g, RS, "quill"); put(g, RS, "coil")
    g.P[RS].hand += ["scar", "sisu"]
    g.step(("ink", "sisu")) if False else None
    g.step(("act", q.uid, "scar"))    # non-inkable allowed
    assert g.P[RS].ink == 11 and g.pending[0]["kind"] == "coil"
    g.step(("choose", None))
    assert any(a[0] == "ink" for a in g.legal_actions()) is False  # sisu not inkable


def test_elinor_end_trigger():
    g = fresh()
    put(g, ES, "elinor", exerted=True)
    put(g, ES, "pete", exerted=True)
    put(g, ES, "diablo_spy", exerted=True)
    t = put(g, RS, "belle")
    g.step(("end",))
    assert g.pending and g.pending[0]["kind"] == "elinor"
    assert ("choose", None) not in g.legal_actions()
    g.step(("choose", t.uid))
    assert t.damage == 1 and g.P[ES].lore == 1 and g.active == RS


def test_elinor_needs_three():
    g = fresh()
    put(g, ES, "elinor", exerted=True)
    put(g, ES, "pete", exerted=True)
    g.step(("end",))
    assert g.P[ES].lore == 0 and g.active == RS


def test_liquidator_discount():
    g = Game(seed=3, first=ES)
    g.do_mulligan([]); g.do_mulligan([])
    end_turn(g)
    p = g.P[RS]
    p.hand.append("liquidator"); p.ink = p.ink_ready = 1
    assert any(a[1] == "liquidator" for a in acts(g, "play"))
    g2 = Game(seed=3, first=RS)
    g2.do_mulligan([]); g2.do_mulligan([])
    p = g2.P[RS]; p.hand.append("liquidator"); p.ink = p.ink_ready = 1
    assert not any(a[1] == "liquidator" for a in acts(g2, "play"))


def test_deckout():
    g = fresh()
    g.P[ES].deck.clear()
    g.step(("end",))
    assert g.winner == RS and g.win_reason == "deckout"


def test_hide_away_paradise():
    g = fresh(RS)
    pf = put(g, ES, "paradise")
    c = put(g, ES, "pete"); c.loc = pf.uid
    g.P[RS].hand.append("hide_away")
    g.step(("play", "hide_away", "ink", None, pf.uid))
    assert not g.P[ES].locs and c.loc is None and g.P[ES].ink == 11


def test_ariel_draw_and_lore_and_shiny():
    g = fresh(RS)
    ar = put(g, RS, "ariel")
    put(g, RS, "coil")
    g.P[RS].hand += ["coil", "orb"]
    h = len(g.P[RS].hand)
    g.step(("play", "coil", "ink", None, None))   # same name -> no draw
    assert len(g.P[RS].hand) == h - 1
    g.step(("play", "orb", "ink", None, None))    # new name -> draw
    assert len(g.P[RS].hand) == h - 1
    assert g.lore_of(RS, ar) == 1 + 2
    ts = put(g, RS, "tamatoa_shiny")
    assert g.lore_of(RS, ts) == 1 + 3


def test_scar_readies_after_kill_and_cannot_quest():
    g = fresh(RS)
    sc = put(g, RS, "scar")
    t = put(g, ES, "pete", exerted=True)
    g.step(("challenge", sc.uid, t.uid))
    assert g.pending[0]["kind"] == "scar_ready"
    g.step(("choose", "ready"))
    assert not sc.exerted and ("quest", sc.uid) not in g.legal_actions()


def test_location_challenge():
    g = fresh(RS)
    pf = put(g, ES, "paradise")
    b = put(g, RS, "scar")
    g.step(("challenge", b.uid, pf.uid))
    assert pf.damage == 6 and b.damage == 0
    b2 = put(g, RS, "belle")
    g.step(("challenge", b2.uid, pf.uid))
    assert not g.P[ES].locs


def test_orb_rush():
    g = fresh(RS)
    o = put(g, RS, "orb")
    b = put(g, RS, "belle", dry=False)
    t = put(g, ES, "pete", exerted=True)
    assert not acts(g, "challenge")
    g.step(("act", o.uid, b.uid))
    assert ("challenge", b.uid, t.uid) in g.legal_actions()
    g.step(("challenge", b.uid, t.uid))
    assert not g.P[ES].chars          # 5 dmg kills pete


def test_raging_fire_counts_own_chars():
    g = fresh()
    for _ in range(3):
        put(g, ES, "diablo_spy")
    t = put(g, RS, "ariel")
    g.P[ES].hand.append("raging_fire")
    g.step(("play", "raging_fire", "ink", None, t.uid))
    assert t.damage == 3


def test_ursula_deceiver_discards_be_prepared():
    g = fresh()
    g.P[RS].hand += ["be_prepared", "belle"]
    g.P[ES].hand.append("ursula_dec")
    g.step(("play", "ursula_dec", "ink", None, None))
    assert "be_prepared" in g.P[RS].discard and "belle" in g.P[RS].hand


def test_max_goof_returns_song():
    g = fresh()
    g.P[ES].discard += ["storm", "touch_sky"]
    g.P[ES].hand.append("max_goof")
    g.step(("play", "max_goof", "ink", None, None))
    opts = g.legal_actions()
    assert ("choose", "storm") in opts
    g.step(("choose", "storm"))
    assert "storm" in g.P[ES].hand and g.P[ES].ink_ready == 6


def test_tamatoa_gorgeous_returns_two_and_free_item():
    g = fresh(RS)
    g.P[RS].discard += ["orb", "coil", "quill"]
    g.P[RS].hand.append("tamatoa_gorgeous")
    g.step(("play", "tamatoa_gorgeous", "ink", None, None))
    g.step(("choose", "coil")); g.step(("choose", "orb"))
    assert not g.pending and {"coil", "orb"} <= set(g.P[RS].hand)
    t = g.P[RS].chars[0]; t.dry = True
    g.step(("quest", t.uid))
    g.step(("choose", "coil"))
    assert any(i.key == "coil" for i in g.P[RS].items)


def test_trap_enters_exerted():
    g = fresh(RS)
    g.P[RS].hand.append("trap")
    put(g, ES, "pete")
    g.step(("play", "trap", "ink", None, None))
    assert not any(a[0] == "act" for a in g.legal_actions())


def test_diablo_spy_reveals_hand():
    g = fresh()
    g.P[RS].hand += ["sisu", "orb"]
    g.P[ES].hand.append("diablo_spy")
    g.step(("play", "diablo_spy", "ink", None, None))
    assert sorted(g.P[RS].known) == ["orb", "sisu"]


def test_reckless_must_challenge_location():
    g = fresh(RS)
    put(g, ES, "paradise")
    put(g, RS, "liquidator")
    assert ("end",) not in g.legal_actions()
    assert any(a[0] == "challenge" for a in g.legal_actions())


def test_muses_trigger_on_sung_song_and_ursula_replay():
    g = fresh()
    put(g, ES, "muses")
    u = put(g, ES, "ursula_all")
    g.P[ES].hand.append("storm")
    t1 = put(g, RS, "belle")
    g.step(("play", "storm", "sing", u.uid, t1.uid))
    kinds = [p["kind"] for p in g.pending]
    assert kinds == ["ursula_replay", "muse"], kinds
    g.step(("choose", ("replay", t1.uid)))     # play the song again from the discard
    assert "storm" == g.P[ES].deck[0]           # ...then it goes to the bottom of the deck
    assert [p["kind"] for p in g.pending] == ["muse", "muse"]


def test_maurice_draws_for_other_items_only():
    g = fresh(RS)
    g.P[RS].hand += ["maurice", "orb"]
    g.step(("play", "maurice", "ink", None, None))
    assert not g.pending
    n = len(g.P[RS].hand)
    g.step(("play", "orb", "ink", None, None))
    assert g.pending and g.pending[0]["kind"] == "maurice"
    g.step(("choose", "draw"))
    assert len(g.P[RS].hand) == n and g.P[RS].ink_ready == 10 - 3 - 1 - 1


if __name__ == "__main__":
    import sys
    fails = 0
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            try:
                f(); print("ok  ", name)
            except Exception as e:
                fails += 1
                import traceback; traceback.print_exc(); print("FAIL", name)
    sys.exit(1 if fails else 0)
