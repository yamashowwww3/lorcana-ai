// duels.ink game tab: small helpers for the person (or Claude) driving the
// screen by hand next to __lorcanaRun. Served with extract.js by the MCP
// bridge (GET http://127.0.0.1:8765/extract.js), so one line loads both:
//   eval(await (await fetch("http://127.0.0.1:8765/extract.js")).text())
// The steps they cover are written up in duels/logs/duels_ui_ops.md.
//   __waitMine(ms)     -> waits (at most ms, default 38 s) for my turn, a prompt for me or the end
//   __step(opts)       -> __lorcanaRun() on the last advice, and the end-turn confirmation if it shows
//   __btn(text)        -> clicks the visible button whose text is exactly `text`; returns the prompts left
//   __trig(list)       -> answers a chain of triggers: every "choose trigger" panel gets 解決, every
//                         yes/no panel takes the next word of list ("pay" | "decline" | "yes")
//   __pos(id)          -> screen point of a card (hand, field, choice panel) for a real click
//   __hoverPop(id)     -> hovers a field card; the popover's rows with their screen points
//   __mull(n)          -> presses the mulligan button (n cards chosen beforehand; 0 = keep)
// Screen points are in screenshot pixels: k = shotWidth / innerWidth (shotWidth 1568 by default,
// window.__shotW to change it).
(() => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const vis = el => { const r = el && el.getBoundingClientRect(); return !!r && r.width > 0 && r.height > 0; };
  const st = () => window.__lorcanaState(true);
  const k = () => (window.__shotW || 1568) / innerWidth;
  const pt = (x, y) => [Math.round(x * k()), Math.round(y * k())];
  const promptsOf = s => (s && s.prompts || []).map(p => p.type + ":" + (p.message || ""));
  const mine = s => s && s.status === "playing" && (s.currentPlayer === s.viewingAs ||
    (s.prompts || []).some(p => p.playerId == null || p.playerId === s.viewingAs));

  window.__waitMine = async function (ms) {
    const t0 = Date.now();
    ms = ms || 38000;   // the javascript tool gives up at 45 s
    while (Date.now() - t0 < ms) {
      const s = st();
      if (s && (s.status !== "playing" || mine(s)))
        return { turn: s.turnNumber, cur: s.currentPlayer === s.viewingAs, prompts: (s.prompts || []).length,
                 status: s.status, winner: s.winner, lore: [s.me.lore, s.opp.lore] };
      await sleep(400);
    }
    return "timeout";
  };

  const buttons = () => [...document.querySelectorAll("button")].filter(b => vis(b) && !b.disabled);
  window.__btn = async function (text, wait) {
    const b = buttons().filter(b => b.textContent.trim() === text);
    if (!b.length) return { n: 0, buttons: buttons().map(b => b.textContent.trim()).filter(t => t && t.length < 24).slice(-8) };
    b[b.length - 1].click();   // the newest panel is drawn last
    await sleep(wait || 1200);
    return { n: b.length, prompts: promptsOf(st()) };
  };

  // a chain of "choose trigger order" + yes/no panels (Maurice's Workshop, Pawpsicle ...)
  window.__trig = async function (list) {
    list = (list || []).slice();
    const out = [];
    for (let i = 0; i < 16; i++) {
      const s = st();
      const ps = (s && s.prompts) || [];
      if (!ps.length) break;
      const p = ps[ps.length - 1];
      if (p.type === "boolean") {
        const w = list.shift() || "decline";
        const label = w === "pay" ? "1インク支払って引く" : w === "yes" ? "はい" : "断る";
        let r = await window.__btn(label);
        if (!r.n && w !== "decline") r = await window.__btn("解決");
        out.push(w + ":" + r.n);
      } else if (p.type === "select_trigger") {
        out.push("resolve:" + (await window.__btn("解決")).n);
      } else { out.push("stop:" + p.type + ":" + (p.message || "")); break; }
    }
    return { out, prompts: promptsOf(st()) };
  };

  window.__step = async function (opts) {
    const r = await window.__lorcanaRun(null, opts);
    await sleep(500);
    const s0 = st();   // only while it is still my turn: the confirmation of my own end of turn
    const dlg = s0 && s0.currentPlayer === s0.viewingAs &&
      [...document.querySelectorAll('[role="alertdialog"],[role="dialog"]')].find(vis);
    const ok = dlg && [...dlg.querySelectorAll("button")].find(b => /ターンを終了|End Turn/.test(b.textContent));
    if (ok) { ok.click(); r.fix = "end-turn dialog"; await sleep(800); }
    const s = st();
    return { stopped: r.stopped, done: r.done, of: r.of, err: (r.log || []).filter(x => x.error).map(x => x.error),
             fix: r.fix || null, cur: s && s.currentPlayer === s.viewingAs, prompts: promptsOf(s),
             lore: s ? [s.me.lore, s.opp.lore] : null, status: s && s.status };
  };

  const SEL = ["data-fanned-card-id", "data-hand-card-id", "data-field-card-id", "data-card-id", "data-instance-id"];
  window.__pos = function (id) {
    for (const a of SEL) {
      const el = [...document.querySelectorAll(`[${a}="${CSS.escape(id)}"]`)].find(vis);
      if (!el) continue;
      const r = el.getBoundingClientRect();
      const y = Math.min(r.top + r.height / 2, innerHeight - 20);   // hand cards reach below the window
      return [...pt(r.left + r.width / 2, Math.max(y, r.top + 10)), a];
    }
    return null;
  };

  window.__hoverPop = async function (id) {
    for (const el of document.querySelectorAll("[data-field-card-id]"))
      for (const t of ["pointerout", "pointerleave", "mouseout", "mouseleave"])
        el.dispatchEvent(new MouseEvent(t, { bubbles: true }));
    await sleep(150);
    const el = document.querySelector(`[data-field-card-id="${CSS.escape(id)}"]`);
    if (!el) return "場に無い";
    const r = el.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
    for (const t of ["pointerover", "pointerenter", "mouseover", "mouseenter", "pointermove", "mousemove"])
      el.dispatchEvent(new MouseEvent(t, { bubbles: true, clientX: x, clientY: y }));
    for (let i = 0; i < 15; i++) {
      await sleep(100);
      const ws = [...document.querySelectorAll("[data-radix-popper-content-wrapper]")].filter(vis);
      const rows = ws.flatMap(w => [...w.querySelectorAll("button, .cursor-pointer")].filter(vis));
      if (rows.length) return rows.map(e => {
        const b = e.getBoundingClientRect();
        return [e.textContent.trim().slice(0, 48), ...pt(b.left + b.width / 2, b.top + b.height / 2)];
      });
    }
    return "ポップアップが出ない";
  };

  // a whole click (pointer + mouse events) on what is drawn at the centre of `el`:
  // React's handlers sit on an inner element, so the events must start there
  function clickCard(el) {
    const r = el.getBoundingClientRect();
    const x = r.left + r.width / 2, y = Math.min(r.top + r.height / 2, innerHeight - 20);
    const hit = document.elementFromPoint(x, y);
    const t0 = hit && el.contains(hit) ? hit : el;
    for (const t of ["pointerover", "pointerenter", "mouseover", "pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      const init = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0,
                     buttons: /up$|click/.test(t) ? 0 : 1 };
      t0.dispatchEvent(t.startsWith("pointer") ? new PointerEvent(t, { ...init, pointerId: 1, pointerType: "mouse", isPrimary: true })
                                               : new MouseEvent(t, init));
    }
  }
  window.__clickCard = id => {
    const el = [...document.querySelectorAll(SEL.map(a => `[${a}="${CSS.escape(id)}"]`).join(","))].find(vis);
    if (!el) return false;
    clickCard(el);
    return true;
  };

  // a choice panel (deck cards, discard, Fortune Hunter ...): click each card of ids
  // (instanceIds; a name picks the card whose image alt is that English name), then
  // the confirm button (確定（n/m）) unless confirm === false
  window.__pick = async function (ids, confirm) {
    ids = Array.isArray(ids) ? ids : [ids];
    const miss = [];
    for (const id of ids) {
      let ok = window.__clickCard(id);
      if (!ok) {
        const img = [...document.querySelectorAll('[role="dialog"] img, [data-fanned-card-id] img')]
          .find(i => vis(i) && i.alt === id);
        const box = img && (img.closest("[data-fanned-card-id]") || img);
        if (box) { clickCard(box); ok = true; }
      }
      if (!ok) miss.push(id);
      await sleep(350);
    }
    if (miss.length) return { error: "見つからない", miss };
    if (confirm === false) return { picked: ids.length };
    const b = buttons().find(b => /^確定/.test(b.textContent.trim()));
    if (!b) return { error: "確定ボタンが無い" };
    b.click();
    await sleep(1200);
    return { prompts: promptsOf(st()) };
  };

  // the mulligan in one call: ids = the instanceIds to put back (lorcana_advise's put_back,
  // or its whole answer); [] keeps the hand. A chosen card shows a red ring (.ring-red-500).
  // Do not press the big "手札を入れ替える" buttons: those are the cards themselves.
  window.__mull = async function (ids) {
    if (ids && !Array.isArray(ids)) ids = (ids.put_back || []).map(x => x.instanceId);
    ids = ids || [];
    const chosen = () => [...document.querySelectorAll("[data-fanned-card-id]")]
      .filter(e => e.querySelector(".ring-red-500")).map(e => e.getAttribute("data-fanned-card-id"));
    for (const id of ids) {
      if (chosen().includes(id)) continue;
      const el = document.querySelector(`[data-fanned-card-id="${CSS.escape(id)}"]`);
      if (!el) return "その札が手札に無い: " + id;
      const r = el.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
      const hit = document.elementFromPoint(x, y) || el;
      for (const t of ["pointerover", "pointerenter", "mouseover", "pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
        const init = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0,
                       buttons: /up$|click/.test(t) ? 0 : 1 };
        hit.dispatchEvent(t.startsWith("pointer") ? new PointerEvent(t, { ...init, pointerId: 1, pointerType: "mouse", isPrimary: true })
                                                  : new MouseEvent(t, init));
      }
      await sleep(400);
    }
    const now = chosen();
    if (now.length !== ids.length || ids.some(id => !now.includes(id))) return { error: "選んだ札が合わない", chosen: now };
    const re = ids.length ? new RegExp("^カード" + ids.length + "枚を入れ替える") : /^手札をキープ/;
    const b = buttons().find(b => re.test(b.textContent.trim()));
    if (!b) return "マリガンのボタンが無い";
    b.click();
    await sleep(2000);
    const s = st();
    return { status: s && s.status, mull: s && s.mull };
  };
  return "lorcana helpers ready";
})();
