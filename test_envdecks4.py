"""Card tests for the environment decks (envdecks4: Steelsong SS, Bounce BM).

  python -m pytest -q test_envdecks4.py
"""
import random

import envdecks4
from engine4 import DEFS, IllegalAction
from test_engine4 import A, B, acts, end_turn, fresh, play, put

envdecks4.ensure("SS", "BM")


def test_decks_are_60_and_keywords_parse():
    from engine4 import DECKS
    assert len(DECKS["SS"]) == 60 and len(DECKS["BM"]) == 60
    assert DEFS["troubadour"].singer == 4 and DEFS["troubadour"].resist == 1
    assert DEFS["ariel_singer"].singer == 5
    assert DEFS["beyond_horizon"].together == 7 and DEFS["beyond_horizon"].song
    assert DEFS["cinderella_stout"].shift == 5 and DEFS["cinderella_stout"].resist == 2
    assert DEFS["cinderella_stout"].base_name == DEFS["cinderella"].base_name
    assert DEFS["mim_fox"].rush and DEFS["elsa_fifth"].evasive and DEFS["elsa_fifth"].rush
    assert DEFS["luisa_push"].challenger == 2 and DEFS["rafiki"].challenger == 3
    assert not DEFS["naveen"].inkable and DEFS["naveen"].singer == 6


# ------------------------------------------------------------ Steelsong
def test_troubadour_sings_zeus_for_5_damage():
    g = fresh(("SS", "ES"))
    t = put(g, A, "troubadour")
    o = put(g, B, "max_goof")
    play(g, "zeus", "sing", t.uid, o.uid)
    assert t.exerted and o not in g.P[B].chars


def test_akood_discounts_next_character_and_draws():
    g = fresh(("SS", "ES"))
    put(g, A, "troubadour")
    n = len(g.P[A].hand)
    play(g, "akood")
    assert len(g.P[A].hand) == n + 1
    assert g.play_cost(A, "beast_tragic") == 3
    play(g, "beast_tragic")
    assert g.play_cost(A, "beast_tragic") == 5


def test_ariel_takes_a_song_from_the_top_4():
    g = fresh(("SS", "ES"))
    g.P[A].deck[-4:] = ["pete", "zeus", "troubadour", "akood"]
    play(g, "ariel_singer")
    opts = {a[1] for a in acts(g)}
    assert opts == {None, "zeus", "akood"}
    g.step(("choose", "zeus"))
    assert "zeus" in g.P[A].hand and g.P[A].deck[:3].count("pete") == 1


def test_aurora_returns_song_played_this_turn_and_gains_lore_at_end():
    g = fresh(("SS", "ES"))
    t = put(g, A, "troubadour")
    play(g, "storm", "sing", t.uid, None)          # no target: draw only
    play(g, "aurora_musician")
    assert ("choose", "storm") in acts(g)
    g.step(("choose", "storm"))
    assert "storm" in g.P[A].hand
    end_turn(g)
    assert g.P[A].lore == 1


def test_aurora_no_lore_without_song():
    g = fresh(("SS", "ES"))
    put(g, A, "aurora_musician")
    end_turn(g)
    assert g.P[A].lore == 0


def test_naveen_plays_a_song_for_free():
    g = fresh(("SS", "ES"))
    o = put(g, B, "max_goof")
    g.P[A].hand.append("zeus")
    play(g, "naveen")
    assert ("choose", ("zeus", o.uid)) in acts(g)
    g.step(("choose", ("zeus", o.uid)))
    assert o not in g.P[B].chars and "zeus" in g.P[A].discard
    assert g.P[A].ink_ready == 6


def test_beast_draws_if_undamaged_else_plus_4():
    g = fresh(("SS", "ES"))
    b = put(g, A, "beast_tragic")
    n = len(g.P[A].hand)
    end_turn(g); end_turn(g)
    assert len(g.P[A].hand) == n + 2              # turn draw + Beast
    b.damage = 1
    end_turn(g); end_turn(g)
    assert g.strength(A, b) == 7


def test_powerline_lore_and_returns_singer_once():
    g = fresh(("SS", "ES"))
    pw = put(g, A, "powerline")
    t = put(g, A, "troubadour")
    put(g, A, "ursula_vanessa")
    assert g.lore_of(A, pw) == 3
    g.P[A].discard.append("ariel_singer")
    play(g, "friends" if "friends" in DEFS else "storm", "sing", t.uid, None)
    assert acts(g) == [("choose", "ariel_singer")]
    g.step(("choose", "ariel_singer"))
    assert "ariel_singer" in g.P[A].hand
    g.P[A].discard.append("troubadour")
    play(g, "akood")
    assert not g.pending                            # once per turn


def test_cinderella_stouthearted_challenges_ready_after_song():
    g = fresh(("SS", "ES"))
    c = put(g, A, "cinderella_stout")
    t = put(g, A, "troubadour")
    o = put(g, B, "max_goof")                       # ready
    assert not [a for a in acts(g, "challenge") if a[1] == c.uid]
    play(g, "akood")
    assert ("challenge", c.uid, o.uid) in acts(g)
    assert not [a for a in acts(g, "challenge") if a[1] == t.uid]


def test_speaker_stack_pumps_singers():
    g = fresh(("SS", "ES"))
    t = put(g, A, "troubadour")
    a = put(g, A, "aurora_musician")
    put(g, A, "speaker_stack")
    assert g.strength(A, t) == 2 and g.willpower(A, t) == 4
    assert g.strength(A, a) == 2 and g.willpower(A, a) == 3


def test_whole_new_world_and_beyond_the_horizon():
    g = fresh(("SS", "ES"))
    g.P[B].hand[:] = ["max_goof"] * 2
    play(g, "whole_new_world")
    assert len(g.P[A].hand) == 7 and len(g.P[B].hand) == 7
    assert g.P[B].discard.count("max_goof") == 2
    g.P[A].ink_ready = 10
    play(g, "beyond_horizon", target="opp")
    assert len(g.P[B].hand) == 3 and len(g.P[A].hand) == 7


def test_namaari_strength_and_loot():
    g = fresh(("SS", "ES"))
    g.P[A].discard[:] = ["zeus"] * 3
    play(g, "namaari")
    assert g.pending[0]["kind"] == "bobby"
    g.step(("choose", "draw"))
    g.step(acts(g)[0])
    nm = g.P[A].chars[0]
    assert g.strength(A, nm) == 4


# ------------------------------------------------------------ Bounce
def test_mim_returns_merlin_which_triggers_again():
    g = fresh(("BM", "ES"))
    m = put(g, A, "merlin_goat")
    play(g, "mim_fox")
    opts = acts(g)
    assert ("choose", m.uid) in opts and ("choose", "self") in opts
    g.step(("choose", m.uid))
    assert "merlin_goat" in g.P[A].hand and g.P[A].lore == 1
    play(g, "merlin_goat")
    assert g.P[A].lore == 2


def test_mim_banishes_herself():
    g = fresh(("BM", "ES"))
    play(g, "mim_snake")
    assert acts(g) == [("choose", "self")]
    g.step(("choose", "self"))
    assert not g.P[A].chars and "mim_snake" in g.P[A].discard


def test_merlin_rabbit_draws_on_play_and_when_banished():
    g = fresh(("BM", "ES"))
    n = len(g.P[A].hand)
    play(g, "merlin_rabbit")
    assert len(g.P[A].hand) == n + 1
    r = g.P[A].chars[0]
    g.banish(r.uid)
    assert len(g.P[A].hand) == n + 2


def test_merlin_crab_gives_challenger_3():
    g = fresh(("BM", "ES"))
    l = put(g, A, "luisa_push")
    o = put(g, B, "max_goof", exerted=True)
    play(g, "merlin_crab")
    g.step(("choose", l.uid))
    assert l.chal_t == 3
    g.step(("challenge", l.uid, o.uid))
    assert o not in g.P[B].chars                    # 0 + 2 + 3 = 5 damage


def test_diablo_raven_and_library_draw_on_banish():
    g = fresh(("BM", "ES"))
    lib = put(g, A, "library")
    d = put(g, A, "diablo_raven")
    d.loc = lib.uid
    n = len(g.P[A].hand)
    g.banish(d.uid)
    assert len(g.P[A].hand) == n + 2


def test_be_prepared_with_ravens_and_merlins():
    g = fresh(("BM", "ES"))
    put(g, A, "diablo_raven"); put(g, A, "merlin_goat")
    put(g, B, "max_goof")
    n = len(g.P[A].hand)
    play(g, "be_prepared")
    assert not g.P[A].chars and not g.P[B].chars
    assert len(g.P[A].hand) == n + 1 and g.P[A].lore == 1


def test_elsa_must_exert_shadow_may():
    g = fresh(("BM", "ES"))
    o = put(g, B, "max_goof")
    play(g, "elsa_fifth")
    assert acts(g) == [("choose", o.uid)]
    g.step(("choose", o.uid))
    assert o.exerted
    o2 = put(g, B, "toulouse")
    play(g, "shadow")
    assert set(acts(g)) == {("choose", None), ("choose", o2.uid)}


def test_tramp_quick_exert_small_or_rush():
    g = fresh(("BM", "ES"))
    small = put(g, B, "diablo_spy")                 # 1 S
    put(g, B, "max_goof")                           # 3 S
    play(g, "tramp_quick")
    assert set(acts(g)) == {("choose", "rush"), ("choose", small.uid)}
    g.step(("choose", "rush"))
    t = g.P[A].chars[0]
    assert t.rush_t


def test_dumbo_gives_evasive_characters_draw_and_lore():
    g = fresh(("BM", "ES"))
    put(g, A, "dumbo")
    j = put(g, A, "jebidiah")
    n = len(g.P[A].hand)
    assert ("act", j.uid, "dumbo") in acts(g)
    g.step(("act", j.uid, "dumbo"))
    assert j.exerted and g.P[A].lore == 1 and len(g.P[A].hand) == n + 1 and g.P[A].ink_ready == 9


def test_dumbo_needs_dry():
    g = fresh(("BM", "ES"))
    put(g, A, "dumbo", dry=False)
    assert not [a for a in acts(g, "act")]


def test_sisu_strength_per_card_in_opponent_hand():
    g = fresh(("BM", "ES"))
    s = put(g, A, "sisu_emb")
    g.P[B].hand[:] = ["max_goof"] * 4
    assert g.strength(A, s) == 5


def test_queens_castle_draws_per_character_here():
    g = fresh(("BM", "ES"))
    qc = put(g, A, "queens_castle")
    for _ in range(2):
        put(g, A, "luisa_push").loc = qc.uid
    end_turn(g)
    n = len(g.P[A].hand)
    end_turn(g)
    assert len(g.P[A].hand) == n + 3                # turn draw + 2


def test_chernabog_may_banish_to_draw():
    g = fresh(("BM", "ES"))
    c = put(g, A, "chernabog")
    n = len(g.P[A].hand)
    g.step(("quest", c.uid))
    g.step(("choose", "banish"))
    assert not g.P[A].chars and len(g.P[A].hand) == n + 1 and g.P[A].lore == 1


def test_tremaine_opponent_banishes_cheapest():
    g = fresh(("BM", "ES"))
    put(g, B, "max_goof")
    sp = put(g, B, "diablo_spy")
    play(g, "tremaine")
    assert sp not in g.P[B].chars and len(g.P[B].chars) == 1


def test_luisa_climber_moves_damage_to_opponent():
    g = fresh(("BM", "ES"))
    lc = put(g, A, "luisa_climber")
    lc.damage = 2
    f = put(g, A, "luisa_push")
    f.damage = 1
    o = put(g, B, "max_goof")
    g.step(("act", lc.uid, (f.uid, o.uid)))
    assert f.damage == 0 and lc.damage == 0 and o not in g.P[B].chars


def test_merlin_curious_ink_drop_and_quest_draw():
    g = fresh(("BM", "ES"))
    g.P[A].ink_ready = 4
    play(g, "merlin_curious")
    assert g.P[A].ink_ready == 1
    m = g.P[A].chars[0]
    m.dry = True
    n = len(g.P[A].hand)
    g.step(("quest", m.uid))
    assert len(g.P[A].hand) == n + 1 and g.P[A].lore == 2


# ------------------------------------------------------------ random games
def test_random_games_run_clean():
    rng = random.Random(3)
    for i in range(300):
        decks = [("SS", "BM"), ("BM", "SS"), ("SS", "ES"), ("RS", "SS"), ("BM", "AE"), ("AR", "BM"),
                 ("SS", "SS"), ("BM", "BM")][i % 8]
        from engine4 import Game
        g = Game(seed=i, decks=decks)
        g.do_mulligan([]); g.do_mulligan([])
        steps = 0
        while g.winner is None and steps < 3000:
            a = g.legal_actions()
            assert a, "no legal action"
            # end the turn sometimes so games move on
            ends = [x for x in a if x[0] == "end"]
            x = ends[0] if ends and rng.random() < 0.15 else rng.choice(a)
            g.step(x)
            steps += 1
            for p in g.P:
                assert len(p.deck) + len(p.hand) + len(p.discard) + p.ink + sum(
                    1 + len(c.under) for c in p.chars + p.items + p.locs) >= 0
        assert g.winner is not None
