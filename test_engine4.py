"""Card tests for the Amber/Emerald (AE) and Amber/Ruby (AR) cards of engine4.

  python -m pytest -q test_engine4.py
test_engine.py (the ES/RS cards) also passes on engine4 with its import
changed to engine4; tools/regress_engine4.py checks that ES vs RS plays
move for move as in engine.py.
"""
from engine4 import Game, DEFS

A, B = 0, 1


def fresh(decks=("AE", "AR"), active=A):
    g = Game(seed=1, first=active, decks=decks)
    g.do_mulligan([]); g.do_mulligan([])
    for p in g.P:
        p.hand.clear(); p.chars.clear(); p.items.clear(); p.locs.clear(); p.discard.clear()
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


def play(g, k, mode="ink", arg=None, target=None):
    g.P[g.active].hand.append(k)
    g.step(("play", k, mode, arg, target))


# ------------------------------------------------------------ Amber/Emerald
def test_aurora_quest_discounts_next_princess_or_queen_once():
    g = fresh()
    au = put(g, A, "aurora")
    g.step(("quest", au.uid))
    assert g.play_cost(A, "kida_protector") == 4
    assert g.play_cost(A, "elinor") == 3           # queen
    assert g.play_cost(A, "mike") == 2              # not royal
    play(g, "kida_atlantean")                        # princess: 1 -> 0, uses the discount
    assert g.P[A].ink_ready == 10
    assert g.play_cost(A, "kida_protector") == 5


def test_lady_gets_strength_per_character_and_lore_at_3():
    g = fresh()
    play(g, "lady_decisive")                         # her own play counts
    lady = g.P[A].chars[0]
    assert g.strength(A, lady) == 1 and g.lore_of(A, lady) == 1
    play(g, "kida_atlantean"); play(g, "aurora")
    assert g.strength(A, lady) == 3 and g.lore_of(A, lady) == 3
    end_turn(g)
    assert g.strength(A, lady) == 0 and g.lore_of(A, lady) == 1


def test_bobby_draw_then_discard():
    g = fresh()
    g.P[A].hand.extend(["mike", "nani"])
    deck = len(g.P[A].deck)
    play(g, "bobby")
    assert g.pending[0]["kind"] == "bobby"
    g.step(("choose", "draw"))
    assert len(g.P[A].deck) == deck - 1
    assert g.pending[0]["kind"] == "discard" and ("choose", None) not in acts(g)
    g.step(("choose", "mike"))
    assert "mike" in g.P[A].discard and len(g.P[A].hand) == 2


def test_finnick_pays_2_to_bounce_small_and_respects_strength():
    g = fresh()
    small = put(g, B, "cinderella")
    big = put(g, B, "beast")
    play(g, "finnick")
    opts = acts(g)
    assert ("choose", small.uid) in opts and ("choose", big.uid) not in opts
    g.step(("choose", small.uid))
    assert g.P[A].ink_ready == 10 - 1 - 2 and "cinderella" in g.P[B].hand
    g = fresh()
    put(g, B, "cinderella")
    g.P[A].ink_ready = 2
    play(g, "finnick")                               # 1 ink left: cannot pay 2
    assert acts(g) == [("choose", None)]


def test_kit_bounces_without_paying():
    g = fresh()
    c = put(g, B, "taffyta_crowd")
    play(g, "kit")
    g.step(("choose", c.uid))
    assert g.P[A].ink_ready == 7 and "taffyta_crowd" in g.P[B].hand


def test_lilo_from_discard_pays_cost_and_enters_exerted():
    g = fresh()
    g.P[A].discard.append("lilo")
    end_turn(g)                                      # B's turn
    assert not g.pending                             # only on her owner's turn
    g.P[A].ink = 3
    g.step(("end",))                                 # A's turn starts: trigger
    assert g.pending and g.pending[0]["kind"] == "lilo"
    g.step(("choose", "play"))
    lilo = [c for c in g.P[A].chars if c.key == "lilo"][0]
    assert lilo.exerted and g.P[A].ink_ready == 1 and "lilo" not in g.P[A].discard
    assert not any(a[0] == "quest" for a in acts(g))


def test_lilo_needs_ink():
    g = fresh()
    g.P[A].discard.append("lilo")
    end_turn(g)
    g.P[A].ink = 1
    g.step(("end",))
    assert acts(g) == [("choose", None)]


def test_willow_discount_once_per_turn_each_and_stacks():
    g = fresh()
    put(g, A, "willow"); put(g, A, "willow")
    assert g.play_cost(A, "nani") == 1
    play(g, "nani")
    while g.pending:
        g.step(("choose", None))
    assert g.P[A].ink_ready == 9
    assert g.play_cost(A, "nani") == 3               # used this turn
    end_turn(g); end_turn(g)
    assert g.play_cost(A, "nani") == 1               # next turn again


def test_willow_played_discounts_the_next_character():
    g = fresh()
    play(g, "willow")
    assert g.play_cost(A, "mike") == 1


def test_mike_reveals_top_for_both_players():
    g = fresh()
    g.P[A].deck.append("nani")                       # character -> hand
    g.P[B].deck.append("teeth")                      # action -> bottom
    play(g, "mike")
    assert "nani" in g.P[A].hand and g.P[B].deck[0] == "teeth" and "teeth" not in g.P[B].hand
    m = g.P[A].chars[0]
    end_turn(g); end_turn(g)
    g.P[A].deck.append("kit"); g.P[B].deck.append("beast")
    g.step(("quest", m.uid))
    assert "kit" in g.P[A].hand and "beast" in g.P[B].hand and "beast" in g.P[B].known


def test_tramp_enterprising_discount_and_pump():
    g = fresh()
    assert g.play_cost(A, "tramp_enterprising") == 2
    lady = put(g, A, "lady_decisive")
    put(g, A, "kida_atlantean")
    assert g.play_cost(A, "tramp_enterprising") == 1
    play(g, "tramp_enterprising")
    g.step(("choose", lady.uid))
    # Lady: +1 (a character was played) +2 (two other characters than Tramp)
    assert g.strength(A, lady) == 3 and g.lore_of(A, lady) == 3


def test_nani_takes_cheap_character_rest_to_bottom():
    g = fresh()
    g.P[A].deck += ["under_sea", "kida_protector", "mike", "bobby"]
    play(g, "nani")
    opts = {a[1] for a in acts(g)}
    assert opts == {None, "mike", "bobby"}
    g.step(("choose", "mike"))
    assert "mike" in g.P[A].hand and set(g.P[A].deck[:3]) == {"under_sea", "kida_protector", "bobby"}


def test_kida_protector_shift_and_minus3_until_my_next_turn():
    g = fresh()
    base = put(g, A, "kida_atlantean", exerted=True)
    opp = put(g, B, "beast")
    g.P[A].hand.append("kida_protector")
    assert ("play", "kida_protector", "shift", base.uid, None) in acts(g, "play")
    g.step(("play", "kida_protector", "shift", base.uid, None))
    kida = [c for c in g.P[A].chars if c.key == "kida_protector"][0]
    assert kida.exerted and kida.under == ["kida_atlantean"] and g.P[A].ink_ready == 7
    assert g.strength(B, opp) == 0 and g.strength(A, kida) == 0
    end_turn(g)
    late = put(g, B, "gothel")                       # played later: not affected
    assert g.strength(B, opp) == 0 and g.strength(B, late) == 3
    end_turn(g)
    assert g.strength(B, opp) == 3 and g.strength(A, kida) == 3


def test_under_the_sea_sing_together_and_bottom():
    g = fresh()
    ch = [put(g, A, k) for k in ("nani", "lady_park")]      # 3 + 5 = 8
    small = put(g, B, "cinderella")
    big = put(g, B, "beast")
    g.P[A].hand.append("under_sea")
    tog = [a for a in acts(g, "play") if a[2] == "together"]
    assert tog == [("play", "under_sea", "together", tuple(sorted(c.uid for c in ch)), None)]
    g.step(tog[0])
    assert all(c.exerted for c in ch)
    assert g.P[B].chars == [big] and g.P[B].deck[0] == "cinderella"
    assert "under_sea" in g.P[A].discard


def test_under_the_sea_needs_8_and_dry_singers():
    g = fresh()
    put(g, A, "nani"); put(g, A, "lady_park", dry=False)
    g.P[A].hand.append("under_sea")
    g.P[A].ink_ready = 7
    assert not acts(g, "play")


def test_kida_then_under_the_sea_sweeps():
    g = fresh()
    put(g, B, "beast"); put(g, B, "gothel")
    play(g, "kida_protector")
    g.P[A].ink_ready = 8
    play(g, "under_sea")
    assert not g.P[B].chars


def test_lady_park_returns_two_cheap_characters():
    g = fresh()
    g.P[A].discard += ["bobby", "mike", "nani"]
    play(g, "lady_park")
    assert {a[1] for a in acts(g)} == {None, "bobby", "mike"}
    g.step(("choose", "bobby")); g.step(("choose", "mike"))
    assert not g.pending and {"bobby", "mike"} <= set(g.P[A].hand)


def test_tramp_street_discount_draw_and_discard():
    g = fresh()
    for k in ("bobby", "mike", "kit"):
        put(g, A, k)
    assert g.play_cost(A, "tramp_street") == 4
    g.P[A].hand.append("nani")
    deck = len(g.P[A].deck)
    play(g, "tramp_street")
    g.step(("choose", "draw"))
    assert len(g.P[A].deck) == deck - 3
    for _ in range(3):
        assert g.pending[0]["kind"] == "discard"
        g.step(acts(g)[0])
    assert len(g.P[A].hand) == 1 and not g.pending


def test_ursula_deceiver_picks_one_of_several_songs():
    g = fresh(decks=("AE", "AR"))
    g.P[B].hand += ["teeth", "islands", "beast"]
    play(g, "ursula_dec")
    assert {a[1] for a in acts(g)} == {"islands", "teeth"}
    g.step(("choose", "islands"))
    assert g.P[B].hand.count("islands") == 0 and "islands" in g.P[B].discard
    assert sorted(g.P[B].known) == sorted(g.P[B].hand)


# --------------------------------------------------------------- Amber/Ruby
def test_taffyta_crowd_and_felix_need_a_location():
    g = fresh(decks=("AR", "AE"))
    g.P[B].lore = 5
    play(g, "taffyta_crowd")
    assert g.P[B].lore == 5
    put(g, A, "carls_house")
    play(g, "taffyta_crowd")
    assert g.P[B].lore == 4
    hand = len(g.P[A].hand)
    play(g, "felix")
    assert len(g.P[A].hand) == hand + 1


def test_angel_second_player_first_turn_and_singer():
    g = fresh(decks=("AR", "AE"), active=A)
    g.first = B
    g.P[A].turns_taken = 1
    assert g.play_cost(A, "angel") == 1
    g.P[A].turns_taken = 2
    assert g.play_cost(A, "angel") == 2
    an = put(g, A, "angel")
    g.P[A].hand.append("islands")
    assert ("play", "islands", "sing", an.uid, None) in acts(g, "play")


def test_cinderella_sings_3():
    g = fresh(decks=("AR", "AE"))
    c = put(g, A, "cinderella")
    g.P[A].deck += ["speedway_finish", "nani"]
    g.P[A].hand.append("islands")
    g.step(("play", "islands", "sing", c.uid, None))
    assert g.pending[0]["kind"] == "islands" and ("choose", None) not in acts(g)
    g.step(("choose", "speedway_finish"))
    assert "speedway_finish" in g.P[A].hand and "speedway_finish" in g.P[A].known


def test_gothel_enters_with_3_damage():
    g = fresh(decks=("AR", "AE"))
    play(g, "gothel")
    assert g.P[A].chars[0].damage == 3


def test_beast_takes_no_damage_challenging_from_a_location():
    g = fresh(decks=("AR", "AE"))
    loc = put(g, A, "carls_house")
    b = put(g, A, "beast", dry=False)                # rush
    t = put(g, B, "nani", exerted=True)
    assert ("challenge", b.uid, t.uid) in acts(g, "challenge")
    g.step(("challenge", b.uid, t.uid))
    assert b not in g.P[A].chars                     # not at a location: takes the damage (willpower 1)
    b2 = put(g, A, "beast")
    b2.loc = loc.uid
    t2 = put(g, B, "nani", exerted=True)
    g.step(("challenge", b2.uid, t2.uid))
    assert b2.damage == 0 and t2 not in g.P[B].chars


def test_teeth_and_ambitions():
    g = fresh(decks=("AR", "AE"))
    mine = put(g, A, "beast")
    t = put(g, B, "kit")
    g.P[A].hand.append("teeth")
    assert ("play", "teeth", "sing", mine.uid, (mine.uid, t.uid)) in acts(g, "play")
    g.step(("play", "teeth", "ink", None, (mine.uid, t.uid)))
    assert mine not in g.P[A].chars and t not in g.P[B].chars    # Beast (willpower 1) pays with its life


def test_storm_on_own_character_when_allowed():
    g = fresh(decks=("ES", "AE"))
    mine = put(g, A, "pete")
    g.P[A].hand.append("storm")
    assert all(a[4] is None for a in acts(g, "play") if a[1] == "storm")   # off: draw only
    g.self_target = (True, False)
    assert any(a[4] == mine.uid for a in acts(g, "play") if a[1] == "storm")


def test_teeth_not_without_opposing_character():
    g = fresh(decks=("AR", "AE"))
    put(g, A, "beast")
    g.P[A].hand.append("teeth")
    assert not acts(g, "play")


def test_carls_house_moves_free_and_gains_lore_once():
    g = fresh(decks=("AR", "AE"))
    ch = put(g, A, "carls_house")
    fin = put(g, A, "speedway_finish")
    c = put(g, A, "felix")
    g.P[A].ink_ready = 0
    assert ("move", c.uid, ch.uid) in acts(g, "move")           # move cost 0
    g.step(("move", c.uid, ch.uid))
    a = ("act", ch.uid, (c.uid, fin.uid))
    assert a in acts(g, "act")
    g.step(a)
    assert c.loc == fin.uid and g.P[A].lore == 1
    assert g.pending[0]["kind"] == "finish"                     # moved from another location
    g.step(("choose", "banish"))
    assert g.P[A].lore == 4 and fin not in g.P[A].locs and c.loc is None
    c.loc = ch.uid
    assert not any(x[1] == ch.uid for x in acts(g, "act"))       # once per turn


def test_finish_line_not_from_outside_a_location():
    g = fresh(decks=("AR", "AE"))
    fin = put(g, A, "speedway_finish")
    c = put(g, A, "felix")
    g.step(("move", c.uid, fin.uid))
    assert not g.pending and g.P[A].ink_ready == 4


def test_starting_line_exerts_damages_and_banished_after_move():
    g = fresh(decks=("AR", "AE"))
    st = put(g, A, "speedway_start")
    fin = put(g, A, "speedway_finish")
    fresh_c = put(g, A, "taffyta_crowd", dry=False)
    weak = put(g, A, "cinderella")
    weak.damage = 1                                  # 2 willpower: dies from the cost
    fresh_c.loc = st.uid; weak.loc = st.uid
    opts = acts(g, "act")
    assert ("act", st.uid, (weak.uid, fin.uid)) in opts
    assert not any(a[2][0] == fresh_c.uid for a in opts)        # must have been in play since turn start
    g.step(("act", st.uid, (weak.uid, fin.uid)))
    assert weak not in g.P[A].chars                  # banished after the move
    assert g.pending[0]["kind"] == "finish"           # but the trigger still happens
    g.step(("choose", "banish"))
    assert g.P[A].lore == 3


def test_taffyta_sour_shift_and_2_lore_once_per_turn():
    g = fresh(decks=("AR", "AE"))
    l1 = put(g, A, "carls_house")
    l2 = put(g, A, "speedway_start")
    base = put(g, A, "taffyta_crowd")
    g.P[A].hand.append("taffyta_sour")
    g.step(("play", "taffyta_sour", "shift", base.uid, None))
    assert g.P[A].ink_ready == 8
    t = [c for c in g.P[A].chars if c.key == "taffyta_sour"][0]
    g.step(("move", t.uid, l1.uid))
    assert g.P[A].lore == 2
    g.step(("move", t.uid, l2.uid))
    assert g.P[A].lore == 2                          # once per turn


def test_elsa_discounts_next_location_by_2():
    g = fresh(decks=("AR", "AE"))
    play(g, "elsa")
    assert g.play_cost(A, "speedway_finish") == 0 and g.play_cost(A, "speedway_start") == 0
    play(g, "carls_house")
    assert g.P[A].ink_ready == 7
    assert g.play_cost(A, "speedway_finish") == 2


def test_minnie_returns_location_on_ink_once_per_turn():
    g = fresh(decks=("AR", "AE"))
    put(g, A, "minnie")
    g.P[A].discard += ["carls_house", "speedway_start"]
    g.P[A].hand.append("beast")
    g.step(("ink", "beast"))
    assert g.pending[0]["kind"] == "minnie"
    g.step(("choose", "carls_house"))
    assert "carls_house" in g.P[A].hand
    g.P[A].ink_extra = 1
    g.P[A].hand.append("gothel")
    g.step(("ink", "gothel"))
    assert not g.pending


def test_rapunzel_heals_up_to_3_and_draws():
    g = fresh(decks=("AR", "AE"))
    c = put(g, A, "gothel")
    c.damage = 3
    hand = len(g.P[A].hand)
    play(g, "rapunzel")
    g.step(("choose", c.uid))
    assert c.damage == 0 and len(g.P[A].hand) == hand + 3


def test_balloons_give_location_evasive_and_return():
    g = fresh(decks=("AR", "AE"))
    loc = put(g, A, "carls_house")
    play(g, "balloons")
    it = g.P[A].items[0]
    assert it.loc == loc.uid
    end_turn(g)
    walker = put(g, B, "nani")
    assert ("challenge", walker.uid, loc.uid) not in acts(g, "challenge")
    end_turn(g)
    g.step(("act", it.uid, None))
    assert "balloons" in g.P[A].hand and not g.P[A].items and g.P[A].ink_ready == 7
    end_turn(g)
    assert ("challenge", walker.uid, loc.uid) in acts(g, "challenge")


def test_jebidiah_in_amber_ruby():
    g = fresh(decks=("AR", "AE"))
    j = put(g, A, "jebidiah")
    t = put(g, B, "nani", exerted=True)
    assert ("quest", j.uid) not in acts(g)
    assert ("end",) not in acts(g)                  # reckless must challenge
    assert ("challenge", j.uid, t.uid) in acts(g)


def test_scrooge_exerts_stand_in_items_too():
    """A stand-in item (a card outside the four decks) among the items Scrooge
    exerts: exerted after the known ones, and no error."""
    import proxy4
    px = proxy4.proxy("14-166")
    g = fresh(("RS", "ES"))
    g.P[A].ink_ready = 0
    for k in ("orb", "coil", "maurice"):
        put(g, A, k)
    s = put(g, A, px)
    g.P[A].hand.append("scrooge")
    a = [x for x in acts(g, "play") if x[1] == "scrooge" and x[2] == "scrooge"]
    assert a
    g.step(a[0])
    assert all(i.exerted for i in g.P[A].items) and s.exerted
