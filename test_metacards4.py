"""The meta decks' most played stand-ins, now played with their effects
(envdecks4.ENV_ID, engine4). Run: py -m pytest test_metacards4.py"""
import envdecks4
import proxy4
from engine4 import DEFS
from test_engine4 import A, B, acts, fresh, play, put

for _k in ("tipo", "cinder_icon", "cinder_dream", "fortisphere", "doc_bold", "flash", "vision", "smee",
           "heihei_cross", "pirates_life", "mal_dragon", "sudden_chill", "hades_schemer", "guidebook",
           "develop_brain"):
    envdecks4.card(_k)


def choose(g, v):
    assert ("choose", v) in g.legal_actions(), (v, g.legal_actions())
    g.step(("choose", v))


def test_duels_ids_map_to_the_cards():
    assert proxy4.key_of("5-157") == "tipo"
    assert proxy4.key_of("1-113") == "mal_dragon"
    assert not DEFS["tipo"].proxy and DEFS["cinder_icon"].shift == 5
    assert DEFS["pirates_life"].song and DEFS["pirates_life"].together == 6


def test_tipo_inks_a_card_exerted():
    g = fresh()
    g.P[A].hand.append("brawl")
    ink0, ready0 = g.P[A].ink, g.P[A].ink_ready
    play(g, "tipo")
    choose(g, "brawl")
    assert g.P[A].ink == ink0 + 1 and "brawl" not in g.P[A].hand
    assert g.P[A].ink_ready == ready0 - DEFS["tipo"].cost        # the new ink is exerted


def test_doc_discards_the_hand_to_draw_two():
    g = fresh()
    g.P[A].hand += ["brawl", "brawl", "brawl"]
    play(g, "doc_bold")
    choose(g, "draw")
    assert len(g.P[A].hand) == 2 and g.P[A].discard.count("brawl") == 3


def test_maleficent_dragon_banishes_chosen_opposing_character():
    g = fresh()
    t = put(g, B, "pete")
    play(g, "mal_dragon")
    choose(g, t.uid)
    assert t not in g.P[B].chars


def test_hades_puts_opposing_character_into_its_owners_inkwell():
    g = fresh()
    t = put(g, B, "pete")
    ink0 = g.P[B].ink
    play(g, "hades_schemer")
    choose(g, t.uid)
    assert t not in g.P[B].chars and g.P[B].ink == ink0 + 1 and "pete" not in g.P[B].discard


def test_vision_takes_one_of_the_top_five():
    g = fresh()
    top = g.P[A].deck[-5:]
    n = len(g.P[A].deck)
    play(g, "vision")
    choose(g, top[0])
    assert top[0] in g.P[A].hand and len(g.P[A].deck) == n - 1


def test_pirates_life_takes_two_lore():
    g = fresh()
    g.P[B].lore = 5
    play(g, "pirates_life")
    assert g.P[A].lore == 2 and g.P[B].lore == 3


def test_sudden_chill_makes_the_opponent_discard():
    g = fresh()
    g.P[B].hand += ["brawl", "pete"]
    play(g, "sudden_chill")
    assert len(g.P[B].hand) == 1 and len(g.P[B].discard) == 1


def test_flash_takes_rush_away():
    g = fresh(decks=("AR", "AE"))
    put(g, B, "pete", exerted=True)
    b = put(g, A, "beast", dry=False)            # Rush
    assert any(a[1] == b.uid for a in acts(g, "challenge"))
    put(g, B, "flash")
    assert not any(a[1] == b.uid for a in acts(g, "challenge"))


def test_guidebook_draws_two():
    g = fresh()
    it = put(g, A, "guidebook")
    n = len(g.P[A].hand)
    g.step(("act", it.uid, None))
    assert len(g.P[A].hand) == n + 2 and it not in g.P[A].items


def test_cinderella_dream_inks_to_draw_after_a_princess():
    g = fresh()
    put(g, A, "cinder_dream")
    play(g, "cinder_dream")                      # a princess played this turn (not dry)
    g.P[A].hand.append("brawl")
    g.step(("end",))
    assert g.pending and g.pending[0]["kind"] == "cinder_dream"
    ink0, hand0 = g.P[A].ink, len(g.P[A].hand)
    choose(g, "brawl")
    assert g.P[A].ink == ink0 + 1 and len(g.P[A].hand) == hand0      # inked one, drew one


def test_cinderella_icon_inks_one_of_the_top_two():
    g = fresh()
    put(g, A, "cinder_icon")
    a, b = g.P[A].deck[-1], g.P[A].deck[-2]
    ink0 = g.P[A].ink
    g.step(("end",))
    assert g.pending[0]["kind"] == "cinder_icon"
    choose(g, (a, "bottom"))
    assert g.P[A].ink == ink0 + 1
    assert g.P[A].deck[0] == b or a == b


def test_heihei_moves_free_for_a_lore():
    g = fresh(decks=("AR", "AE"))
    l1, l2 = put(g, A, "carls_house"), put(g, A, "speedway_finish")
    h = put(g, A, "heihei_cross")
    h.loc = l1.uid
    ready = g.P[A].ink_ready
    g.step(("act", h.uid, ("heihei", l2.uid)))
    assert h.loc == l2.uid and g.P[A].lore >= 1 and g.P[A].ink_ready == ready
    assert not any(a[1] == h.uid for a in acts(g, "act"))           # once a turn


def test_smee_hurts_himself_without_a_captain():
    g = fresh()
    s = put(g, A, "smee", exerted=True)
    g.step(("end",))
    assert s.damage == 1 or s not in g.P[A].chars
