// duels.ink game tab: read the game state for the Lorcana AI (duels/mcp_server.py).
// Run this whole file once in the game tab (Claude in Chrome: javascript tool), then
//   __lorcanaState()        -> compact state as a JSON string (pass it to lorcana_advise)
//   __lorcanaBridge(8765)   -> from now on, every new state is posted to the MCP server
//                              (http://127.0.0.1:8765), so lorcana_advise needs no argument
//   __lorcanaBridgeStop()
// The compact format is the one of compact() in duels/convert.py (version 1).
(() => {
  const LOC = ["locationInstanceId", "atLocationInstanceId", "atLocationId", "locationId", "atLocation", "location"];
  const HEAVY = new Set(["rulesText", "imageUrl", "imageUrls", "flavorText", "artist", "abilities", "keywords",
                         "image", "images", "setName", "illustrators", "text", "cinematic", "youtubeUrl"]);

  function findGame() {
    const els = document.querySelectorAll(
      "[data-hand-card-id],[data-field-card-id],[data-player-hand],[data-drop-zone],[data-ink-zone]");
    for (const el of els) {
      const fk = Object.keys(el).find(k => k.startsWith("__reactFiber"));
      if (!fk) continue;
      let f = el[fk];
      for (let i = 0; f && i < 80; i++, f = f.return) {
        const p = f.memoizedProps;
        if (p && p.game && (p.game.myPlayer || p.game.opponent)) return p.game;
      }
    }
    return null;
  }

  let names = {};
  // The React game object (what findGame() returns) has the definition id in `id` ("9-75");
  // WebSocket game_update cards have `definitionId`.
  const defOf = c => typeof c === "string" ? c : (c && (c.definitionId || c.cardId || c.defId ||
    (typeof c.id === "string" && /^\d+-\d+$/.test(c.id) ? c.id : null) ||
    (c.definition && defOf(c.definition)) || (c.card && defOf(c.card)))) || null;
  const nameOf = c => (c && (c.fullName || c.name || c.cardName || (c.definition && nameOf(c.definition)))) || null;

  function card(c) {
    if (c && typeof c.card === "object" && c.card && !("instanceId" in c)) c = c.card;
    const d = defOf(c), n = typeof c === "object" ? nameOf(c) : null;
    if (d && n) names[d] = Number.isInteger(c.cost) ? [n, c.cost] : n;
    if (!c || typeof c !== "object") return { d };
    let loc = null;
    for (const f of LOC) { const v = c[f]; if (v) { loc = typeof v === "object" ? v.instanceId : v; break; } }
    const u = (c.cardsUnder || []).map(x => {
      const ud = defOf(x), un = typeof x === "object" ? nameOf(x) : null;
      if (ud && un) names[ud] = un;
      return ud;
    });
    const o = { d, i: c.instanceId, dmg: c.damage || 0, ex: !!c.exerted, new: !!c.justPlayed, u, loc };
    if (c.appliedEffects && c.appliedEffects.length) o.eff = c.appliedEffects;
    return o;
  }
  function ink(x) {
    if (x && x.hidden === false && x.card) return { d: card(x.card).d, ex: !!x.exerted };
    if (x && !("hidden" in x) && defOf(x)) return { d: card(x).d, ex: !!x.exerted };
    return { d: null, ex: !!(x && x.exerted) };
  }
  function player(p, me) {
    p = p || {};
    const o = {
      lore: p.lore || 0, deckCount: p.deckCount,
      field: (p.field || []).map(card), items: (p.items || []).map(card), locations: (p.locations || []).map(card),
      inkwell: (p.inkwell || []).map(ink),
      discard: (p.discard || []).map(c => { const x = card(c); return { d: x.d, i: x.i || null }; }),
    };
    if (me) o.hand = (p.hand || []).map(card);
    else {
      o.handCount = p.handCount != null ? p.handCount : (p.hand || []).length;
      o.revealedHand = p.revealedHand ? p.revealedHand.map(c => card(c).d) : null;
      if (p.activePlayRestrictions) o.restrictions = p.activePlayRestrictions;
    }
    return o;
  }
  const strip = v => JSON.parse(JSON.stringify(v == null ? null : v, (k, x) => HEAVY.has(k) ? undefined : x));

  window.__lorcanaState = function (asObject) {
    const g = findGame();
    if (!g) return asObject ? null : "null";
    names = {};
    const st = {
      v: 1, id: g.id, stateVersion: g.stateVersion, status: g.status, viewingAs: g.viewingAs,
      currentPlayer: g.currentPlayer, firstPlayer: g.firstPlayer, turnNumber: g.turnNumber,
      hasInkedThisTurn: !!g.hasInkedThisTurn, winner: g.winner || null,
      me: player(g.myPlayer, true), opp: player(g.opponent, false),
      aa: strip(g.availableActions) || {}, prompts: strip(g.pendingPrompts) || [], mull: strip(g.mulliganState),
    };
    if (g.opponentPlayRestrictions && g.opponentPlayRestrictions.length) st.opp.restrictions = g.opponentPlayRestrictions;
    st.names = names;
    return asObject ? st : JSON.stringify(st);
  };

  let timer = null, last = null;
  window.__lorcanaBridge = function (port) {
    port = port || 8765;
    if (timer) clearInterval(timer);
    const url = "http://127.0.0.1:" + port + "/state";
    const tick = () => {
      const st = window.__lorcanaState(true);
      if (!st) return;
      const key = st.id + ":" + st.stateVersion + ":" + (st.prompts || []).length;
      if (key === last) return;
      last = key;
      fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(st) })
        .catch(e => { console.warn("lorcana bridge:", e); last = null; });
    };
    tick();
    timer = setInterval(tick, 500);
    return "bridge on " + url;
  };
  window.__lorcanaBridgeStop = function () { if (timer) clearInterval(timer); timer = null; return "stopped"; };
  return "lorcana extract ready";
})();
