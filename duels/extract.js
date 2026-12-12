// duels.ink game tab: read the game state for the Lorcana AI (duels/mcp_server.py).
// Run this whole file once in the game tab (Claude in Chrome: javascript tool), then
//   __lorcanaState()        -> compact state as a JSON string (pass it to lorcana_advise)
//   __lorcanaBridge(8765)   -> from now on, every new state is posted to the MCP server
//                              (http://127.0.0.1:8765), so lorcana_advise needs no argument
//   __lorcanaBridgeStop()
//   __lorcanaRun()          -> plays the last advice's sure steps on screen (up to the first branch),
//                              ending the turn within 2 minutes; see "run" below
//   __lorcanaGuard(opts)    -> ends my turn at the time limit (started by __lorcanaBridge)
// The compact format is the one of compact() in duels/convert.py (version 1).
// Short loader (the MCP server's bridge serves this file), for every game:
//   fetch("http://127.0.0.1:8765/extract.js").then(r => r.text()).then(t => (0, eval)(t)).then(() => __lorcanaBridge())
(() => {
  // run again (a new game): stop the timers of the copy loaded before
  try { window.__lorcanaBridgeStop && window.__lorcanaBridgeStop(); } catch (e) { /* none */ }
  try { window.__lorcanaGuard && window.__lorcanaGuard(false); } catch (e) { /* none */ }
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
      // cards of the opponent's hand shown face up one by one (a card revealed from the
      // deck and put into the hand): not confirmed on duels.ink yet, kept if it is there
      if (!o.revealedHand && Array.isArray(p.hand)) {
        const shown = p.hand.map(c => defOf(c)).filter(Boolean);
        if (shown.length) o.revealedHand = shown;
      }
      if (p.activePlayRestrictions) o.restrictions = p.activePlayRestrictions;
    }
    return o;
  }
  const strip = v => JSON.parse(JSON.stringify(v == null ? null : v, (k, x) => HEAVY.has(k) ? undefined : x));

  // Deck colours (public in Lorcana). game.mulliganInks = {myInks: [...]} at
  // the mulligan; the opponent's colours are looked for under any key of
  // mulliganInks / opponent / opponents naming inks or colours (field not
  // confirmed yet). Kept per game, since mulliganInks may go after the mulligan.
  const COLORS = new Set(["amber", "amethyst", "emerald", "ruby", "sapphire", "steel"]);
  const isColors = a => Array.isArray(a) && a.length > 0 && a.length <= 2 && a.every(x => COLORS.has(String(x).toLowerCase()));
  function findColors(o, depth) {
    if (!o || typeof o !== "object" || depth > 3) return null;
    for (const k of Object.keys(o)) {
      if (/^(hand|field|items|locations|inkwell|discard|deck)$/.test(k)) continue;
      const v = o[k];
      if (/ink|colou?r/i.test(k) && isColors(v)) return v.map(x => String(x).toLowerCase());
      if (v && typeof v === "object") { const r = findColors(v, depth + 1); if (r) return r; }
    }
    return null;
  }
  const inksSeen = {};
  function inks(g) {
    const mi = g.mulliganInks || {};
    const prev = inksSeen[g.id] || {};
    const me = isColors(mi.myInks) ? mi.myInks : prev.me || null;
    let opp = null;
    for (const k of Object.keys(mi)) if (k !== "myInks" && isColors(mi[k])) opp = mi[k];
    opp = opp || findColors(g.opponent, 0) || findColors(g.opponents, 0) || prev.opp || null;
    inksSeen[g.id] = { me, opp };
    return inksSeen[g.id];
  }

  window.__lorcanaState = function (asObject) {
    const g = findGame();
    if (!g) return asObject ? null : "null";
    names = {};
    const st = {
      v: 1, id: g.id, stateVersion: g.stateVersion, status: g.status, viewingAs: g.viewingAs,
      currentPlayer: g.currentPlayer, firstPlayer: g.firstPlayer, turnNumber: g.turnNumber,
      hasInkedThisTurn: !!g.hasInkedThisTurn, winner: g.winner || null,
      bot: g.isBotGame === true, mm: g.isMatchmaking !== false,   // auto mode runs only when bot && !mm
      me: player(g.myPlayer, true), opp: player(g.opponent, false),
      aa: strip(g.availableActions) || {}, prompts: strip(g.pendingPrompts) || [], mull: strip(g.mulliganState),
    };
    if (g.opponentPlayRestrictions && g.opponentPlayRestrictions.length) st.opp.restrictions = g.opponentPlayRestrictions;
    st.inks = inks(g);
    st.names = names;
    return asObject ? st : JSON.stringify(st);
  };

  let timer = null, last = null, bridgePort = null;
  window.__lorcanaBridge = function (port, opts) {
    port = port || 8765;
    bridgePort = port;
    if (!opts || opts.guard !== false) window.__lorcanaGuard(opts && opts.guard);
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

  // ------------------------------------------------------------------ run
  // __lorcanaRun(advice?, opts?) plays the advice's sure steps (steps[0..do_now))
  // on screen, one after another, and stops at the first branch: a prompt, a
  // step it cannot do, a failure, or do_now. advice = what lorcana_advise
  // returned (object or JSON); omitted, it is fetched from the bridge
  // (GET /advice: the last advice the MCP server gave). Returns a promise of
  // {done, of, stopped, log, ...}; __lorcanaRunStatus() shows the same while
  // it runs.
  // Time: every turn ends within opts.turnLimitMs (default 120 s; 240 s,
  // opts.noClockMs, when the game has no clock) of its start and before the
  // duels.ink clock runs out; past that, the remaining steps are
  // dropped and the turn is ended. Actions follow each other with no added
  // pause (only the wait for the screen to react).
  // __lorcanaGuard(opts) watches my turns (started by __lorcanaBridge) and ends
  // the turn at that limit if nothing else did.
  // noClockMs: the turn limit in games with no duels.ink clock (friend games
  // with the clock off): there is no time-out to fear, only the friend waiting.
  const DEF = { turnLimitMs: 120000, noClockMs: 240000, marginMs: 8000, stepMs: 1500, replanMs: 20000, endMs: 3000 };
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const frame = () => new Promise(r => requestAnimationFrame(() => r()));
  const esc = v => CSS.escape(String(v));
  const myTurn = g => !!g && g.status === "playing" && g.currentPlayer === g.viewingAs;
  const handIds = g => new Set(((g && g.myPlayer && g.myPlayer.hand) || []).map(c => c.instanceId));
  const prompts = g => (g && g.pendingPrompts) || [];
  const canEnd = g => !!(g && g.availableActions && g.availableActions.canEndTurn);

  function clockLeft(g) {
    const t = g && g.timerView;
    if (!t || t.myTimeRemainingMs == null) return Infinity;
    return t.myTimerTicking ? Math.max(0, t.myTimeRemainingMs - (Date.now() - t.serverTimestamp)) : t.myTimeRemainingMs;
  }
  const turn = { key: null, t0: 0, ended: false };
  function noteTurn(g) {
    if (!myTurn(g)) { turn.key = null; return; }
    const k = g.id + ":" + g.turnNumber;
    if (k !== turn.key) { turn.key = k; turn.t0 = Date.now(); turn.ended = false; }
  }
  // when this turn must be over (ms since epoch)
  // A game with no clock (a private table without time control) gets
  // o.noClockMs (240 s: the friend should not wait long), or turnLimitMs if given.
  function deadline(g, o) {
    noteTurn(g);
    const left = clockLeft(g);
    const limit = left === Infinity && !(o.userLimit) ? o.noClockMs : o.turnLimitMs;
    return Math.min(turn.t0 + limit, Date.now() + left) - o.marginMs;
  }

  function visible(el) { const r = el && el.getBoundingClientRect(); return !!r && r.width > 0 && r.height > 0; }
  const pick = sel => [...document.querySelectorAll(sel)].find(visible) || null;
  function center(el) { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; }
  function fire(target, type, x, y) {
    const init = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0,
                   buttons: /up$/.test(type) ? 0 : 1 };
    if (type.startsWith("pointer"))
      target.dispatchEvent(new PointerEvent(type, { ...init, pointerId: 1, pointerType: "mouse", isPrimary: true }));
    else target.dispatchEvent(new MouseEvent(type, init));
  }
  const at = (x, y) => document.elementFromPoint(x, y) || document.body;
  // a point inside zone `el` where no card is (a drop there must not shift or sing)
  function freePoint(el) {
    const r = el.getBoundingClientRect();
    for (const fx of [0.92, 0.08, 0.5, 0.75, 0.25])
      for (const fy of [0.5, 0.2, 0.8]) {
        const x = r.left + r.width * fx, y = r.top + r.height * fy;
        if (!document.elementsFromPoint(x, y).some(e => e.closest("[data-card]"))) return { x, y };
      }
    return center(el);
  }

  // a point of `el` that is on screen and not covered, and the element there.
  // Hand cards reach below the window (their centre is off screen), and the
  // React handlers sit on an inner div, so events must start at what is hit.
  // With `cardId`, the point must be on that field card: a location's frame
  // ([data-location-id]) also holds the characters standing there.
  function pressPoint(el, cardId) {
    const r = el.getBoundingClientRect();
    const x0 = Math.max(r.left, 0), x1 = Math.min(r.right, innerWidth);
    const y0 = Math.max(r.top, 0), y1 = Math.min(r.bottom, innerHeight);
    if (x1 - x0 < 2 || y1 - y0 < 2) return null;
    for (const fy of [0.5, 0.3, 0.7, 0.15, 0.85])
      for (const fx of [0.5, 0.3, 0.7, 0.15, 0.85]) {
        const x = x0 + (x1 - x0) * fx, y = y0 + (y1 - y0) * fy;
        const hit = document.elementFromPoint(x, y);
        if (!hit || !el.contains(hit)) continue;
        if (cardId) {
          const card = hit.closest("[data-field-card-id]");
          if (!card || card.getAttribute("data-field-card-id") !== cardId) continue;
        }
        return { x, y, hit };
      }
    return null;
  }
  // a whole click on `el` (on card `cardId`, if given) at a visible point of it
  function clickAt(el, cardId) {
    const p = pressPoint(el, cardId);
    if (!p) return false;
    for (const t of ["pointerover", "pointerenter", "mouseover", "pointerdown", "mousedown", "pointerup", "mouseup", "click"])
      fire(p.hit, t, p.x, p.y);
    return true;
  }

  // drag `src` (a card in hand) to the point findTarget() returns once
  // the drag has begun (drop zones and targets are marked only during a drag).
  // Cards on the field do not drag this way (the drag is cancelled on the
  // next move): those go through the hover popover, see act().
  async function drag(src, findTarget) {
    const p = pressPoint(src);
    if (!p) return "札が画面に見えない";
    const a = { x: p.x, y: p.y };
    fire(p.hit, "pointerdown", a.x, a.y);
    fire(p.hit, "mousedown", a.x, a.y);
    await frame();
    for (const d of [3, 6, 10]) { fire(document, "pointermove", a.x + d, a.y - d); fire(document, "mousemove", a.x + d, a.y - d); }
    await frame(); await frame();
    if (!document.body.hasAttribute("data-drag-type")) {
      fire(p.hit, "pointerup", a.x, a.y);
      fire(window, "mouseup", a.x, a.y);
      return "ドラッグが始まらない";
    }
    const b = findTarget();
    if (!b) {   // drop back where it started = cancel
      fire(at(a.x, a.y), "mouseup", a.x, a.y);
      await sleep(200);
      return "ドロップ先が見つからない";
    }
    for (let i = 1; i <= 6; i++) {
      const x = a.x + (b.x - a.x) * i / 6, y = a.y + (b.y - a.y) * i / 6;
      fire(window, "pointermove", x, y); fire(window, "mousemove", x, y);
      await frame();
    }
    fire(at(b.x, b.y), "pointerup", b.x, b.y);
    fire(at(b.x, b.y), "mouseup", b.x, b.y);
    return null;
  }
  const targetOf = sel => () => { const el = pick(sel); return el ? center(el) : null; };
  const zoneOf = sel => () => { const el = pick(sel); return el ? freePoint(el) : null; };

  const POP = "[data-radix-popper-content-wrapper]";
  // the popover of the card hovered before may still be open: its rows must not be clicked
  async function closePopovers() {
    if (!document.querySelector(POP)) return;
    for (const el of document.querySelectorAll("[data-field-card-id]"))
      for (const t of ["pointerout", "pointerleave", "mouseout", "mouseleave"]) fire(el, t, -1, -1);
    for (let i = 0; i < 10 && document.querySelector(POP); i++) await sleep(60);
  }
  // the open popover nearest to `cardEl` (it opens beside its card)
  function popoverOf(cardEl) {
    const c = center(cardEl);
    let best = null, bd = Infinity;
    for (const w of document.querySelectorAll(POP)) {
      if (!visible(w)) continue;
      const r = w.getBoundingClientRect();
      const dx = Math.max(r.left - c.x, 0, c.x - r.right), dy = Math.max(r.top - c.y, 0, c.y - r.bottom);
      const d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = w; }
    }
    return best;
  }
  // hover a field card and click the popover row whose text matches `re`
  async function popover(cardEl, re) {
    await closePopovers();
    const p = center(cardEl);
    for (const t of ["pointerover", "pointerenter", "mouseover", "mouseenter", "pointermove", "mousemove"]) fire(cardEl, t, p.x, p.y);
    for (let i = 0; i < 15; i++) {
      await sleep(100);
      const w = popoverOf(cardEl);
      if (!w) continue;
      // action rows are clickable (cursor-pointer); card text may mention the same word
      const rows = [...w.querySelectorAll("button, div")]
        .filter(e => visible(e) && re.test(e.textContent || ""));
      const live = rows.filter(e => e.tagName === "BUTTON" || /cursor-pointer/.test(String(e.className)) ||
                                    e.closest("button, .cursor-pointer"));
      if (live.length) rows.splice(0, rows.length, ...live);
      if (rows.length) {
        rows.sort((x, y) => (x.textContent || "").length - (y.textContent || "").length);
        rows[0].click();
        return null;
      }
    }
    return "ポップアップの項目が見つからない";
  }
  // after a popover choice that asks for a target: click card `id`, found by
  // the first of `sels` that shows up
  async function clickTarget(sels, id) {
    for (let i = 0; i < 20; i++) {
      await sleep(i ? 100 : 300);   // the cards are there before the game waits for a pick
      for (const sel of sels) {
        const el = pick(sel);
        if (el && clickAt(el, id)) return null;
      }
    }
    return "対象が見つからない";
  }
  // hover `cardEl`, choose the row matching `re`, then click the target
  async function popoverTo(cardEl, re, sels, id) {
    const why = await popover(cardEl, re);
    if (why) return why;
    const why2 = await clickTarget(sels, id);
    if (why2) cancelPick();
    return why2;
  }
  function cancelPick() {
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  }

  async function endTurn() {
    const btn = pick('button[data-coach-mark="end-turn"]') ||
      [...document.querySelectorAll("button")].find(b => visible(b) && /ターンを終了|End Turn/i.test(b.textContent || ""));
    if (!btn || btn.disabled) return "ターン終了ボタンが押せない";
    const v0 = (findGame() || {}).stateVersion;
    btn.click();
    for (let i = 0; i < 30; i++) {
      await sleep(100);
      const g = findGame();
      if (!g || g.stateVersion !== v0) return null;
      // every open dialog: a reveal (Spy's look at the hand) is a dialog too and may come first
      const ok = [...document.querySelectorAll('[role="alertdialog"], [role="dialog"]')]
        .flatMap(d => [...d.querySelectorAll("button")])
        .find(b => visible(b) && /ターンを終了|End Turn/i.test(b.textContent || ""));
      if (ok) { ok.click(); return null; }
    }
    return null;
  }

  // one step on screen; returns null (done) or why it was not done
  async function act(s) {
    const d = s.duels || {};
    const hand = id => id && document.querySelector(`[data-hand-card-id="${esc(id)}"]`);
    const field = id => id && document.querySelector(`[data-field-card-id="${esc(id)}"]`);
    // right after a banish or a popover the hand may still be re-rendering and
    // refuse a drag for a moment: look the card up again and retry
    const dragHand = async (id, findTarget) => {
      let why = null;
      for (let k = 0; k < 4; k++) {
        if (k) await sleep(350);
        const el = hand(id);
        if (!el) return "手札にその札が無い";
        why = await drag(el, findTarget);
        if (why !== "ドラッグが始まらない" && why !== "札が画面に見えない") return why;
      }
      return why;
    };
    if (s.find_by_name) return "IDの無い札がある（局面を取り直す）";
    switch (d.type) {
      case "ADD_TO_INK": {
        if (!hand(d.cardInstanceId)) return "手札にその札が無い";
        return dragHand(d.cardInstanceId, zoneOf('[data-drop-zone="ink"]'));
      }
      case "PLAY_CARD": {
        if (!hand(d.cardInstanceId)) return "手札にその札が無い";
        if (d.alternativePlayCost || d.discardedCardIds) return "別コストのプレイは手で";
        const sing = d.singerInstanceIds || [];
        if (sing.length > 1) return "合唱は手で";
        const to = sing.length === 1 ? targetOf(`[data-singer-id="${esc(sing[0])}"]`)
          : d.shiftTargetInstanceId ? targetOf(`[data-shift-target-id="${esc(d.shiftTargetInstanceId)}"]`)
          : zoneOf('[data-drop-zone="field"]');
        return dragHand(d.cardInstanceId, to);
      }
      case "QUEST": {
        const el = field(d.cardInstanceId);
        if (!el) return "場にそのキャラが無い";
        return popover(el, /クエスト|Quest/i);
      }
      case "ATTACK": {
        const el = field(d.attackerInstanceId);
        if (!el) return "場にそのキャラが無い";
        const t = esc(d.targetInstanceId);
        return popoverTo(el, /チャレンジ|Challenge/i,
          [`[data-attack-target-id="${t}"]`, `[data-field-card-id="${t}"]`], d.targetInstanceId);
      }
      case "MOVE_TO_LOCATION": {
        const el = field(d.characterInstanceId);
        if (!el) return "場にそのキャラが無い";
        const t = esc(d.locationInstanceId);
        // the location card itself: the middle of its frame may be a character already there
        return popoverTo(el, /移動|Move/i,
          [`[data-field-card-id="${t}"]`, `[data-location-id="${t}"]`], d.locationInstanceId);
      }
      case "END_TURN":
        return endTurn();
      default:
        return (s.op || d.type || "この手") + "は手で（または lorcana_advise の答えで）";
    }
  }

  // wait until the game shows the result of an action (not a fixed delay)
  async function settle(v0, ms) {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) {
      await sleep(80);
      const g = findGame();
      if (g && g.stateVersion !== v0) {
        const t1 = Date.now();
        while (Date.now() - t1 < 3000) {
          const h = findGame();
          if (!h || !(h.animationQueue && h.animationQueue.length)) break;
          await sleep(80);
        }
        await sleep(350);
        return findGame();
      }
    }
    return null;
  }

  let run = null;
  window.__lorcanaRunStatus = () => JSON.stringify(run);
  window.__lorcanaRunStop = () => { if (run && !run.finished) run.stop = true; return "stopping"; };
  window.__lorcanaRun = async function (advice, opts) {
    const o = { ...DEF, ...(opts || {}), userLimit: !!(opts && opts.turnLimitMs != null) };
    if (run && !run.finished) return { stopped: "実行中（__lorcanaRunStop() で止める）" };
    run = { done: 0, of: 0, log: [], finished: false, stopped: null };
    const R = run;
    const finish = (why, extra) => { Object.assign(R, { stopped: why, finished: true }, extra || {}); return R; };
    try {
      if (advice == null) {
        const r = await fetch("http://127.0.0.1:" + (o.port || bridgePort || 8765) + "/advice");
        advice = (await r.json()).advice;
      } else if (typeof advice === "string") advice = JSON.parse(advice);
      if (!advice || advice.kind !== "turn" || !advice.steps)
        return finish("ターンの助言ではない（kind=" + (advice && advice.kind) + "）");
      let g = findGame();
      if (!myTurn(g)) return finish("自分のターンではない");
      if (advice.game && advice.game !== g.id) return finish("別のゲームの助言");
      if (advice.turnNumber != null && advice.turnNumber !== g.turnNumber) return finish("前のターンの助言");
      const steps = advice.steps.slice(0, advice.do_now != null ? advice.do_now : advice.steps.length);
      R.of = steps.length;
      for (let i = 0; i < steps.length; i++) {
        const s = steps[i];
        if (R.stop) return finish("止めた");
        g = findGame();
        if (!myTurn(g)) return finish("相手のターンになった");
        if (prompts(g).length) return finish("選択待ち（lorcana_advise で答える）");
        const dl = deadline(g, o), now = Date.now();
        if (now + o.stepMs + o.endMs > dl && !(s.duels && s.duels.type === "END_TURN")) {
          const why = await endTurn();
          turn.ended = !why;
          return finish("時間切れ前にターン終了", { note: why || undefined });
        }
        const v0 = g.stateVersion, inHand = handIds(g), t1 = Date.now();
        const why = await act(s);
        const entry = { i, op: s.op, card: s.card, ms: Date.now() - t1 };
        R.log.push(entry);
        if (why) { entry.error = why; return finish("できなかった: " + why); }
        const h = await settle(v0, 5000);
        entry.ms = Date.now() - t1;
        if (!h) { entry.error = "画面が反応しない"; return finish("画面が反応しない"); }
        const id = s.duels && s.duels.cardInstanceId;
        if (id && inHand.has(id) && handIds(h).has(id) && /ADD_TO_INK|PLAY_CARD/.test(s.duels.type)) {
          entry.error = "札が手札に残った"; return finish("札が手札に残った");
        }
        R.done = i + 1;
        if (s.duels && s.duels.type === "END_TURN") { turn.ended = true; return finish(null); }
        if (prompts(h).length) return finish("選択待ち（lorcana_advise で答える）");
      }
      return finish(R.of < advice.steps.length ? "分岐（局面を取り直して lorcana_advise）"
                                                : "ここまで実行（続きは lorcana_advise）");
    } catch (e) {
      return finish("エラー: " + (e && e.message || e));
    }
  };

  // ends my turn at the time limit if nothing else did
  let guard = null;
  window.__lorcanaGuard = function (opts) {
    const o = { ...DEF, ...(opts || {}), userLimit: !!(opts && opts.turnLimitMs != null) };
    if (guard) clearInterval(guard);
    if (opts === false) { guard = null; return "guard off"; }
    noteTurn(findGame());
    guard = setInterval(async () => {
      const g = findGame();
      if (!myTurn(g)) { noteTurn(g); return; }
      if (turn.ended || (run && !run.finished)) return;
      if (Date.now() < deadline(g, o) || !canEnd(g) || prompts(g).length) return;
      turn.ended = true;
      const why = await endTurn();
      console.warn("lorcana guard: 時間切れ前にターン終了", why || "");
    }, 1000);
    return "guard on: turn limit " + o.turnLimitMs / 1000 + " s" +
      (o.userLimit ? "" : " (" + o.noClockMs / 1000 + " s with no clock)");
  };
  return "lorcana extract ready";
})();
