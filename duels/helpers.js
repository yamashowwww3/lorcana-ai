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

  // triggers during the opponent's turn whose answer lorcana_advise always gives by a fixed rule;
  // answered here so the wait goes on (Diablo - Devoted Herald: draw while my deck has 7+ cards)
  async function autoTrigger(s) {
    const p = ((s && s.prompts) || []).slice(-1)[0];
    if (!p || p.type !== "select_trigger" || s.currentPlayer === s.viewingAs) return false;
    const t = (p.triggers || []).find(x => x.status === "pending") || (p.triggers || [])[0];
    if (!t || t.sourceCardName !== "Diablo - Devoted Herald") return false;
    const r = await window.__btn((s.me.deckCount || 0) >= 7 ? "解決" : "断る", 800);
    if (r.n) (window.__autoLog = window.__autoLog || []).push([s.turnNumber, t.sourceCardName, s.me.deckCount]);
    return !!r.n;
  }

  window.__waitMine = async function (ms) {
    const t0 = Date.now();
    ms = ms || 38000;   // the javascript tool gives up at 45 s
    while (Date.now() - t0 < ms) {
      let s = st();
      if (await autoTrigger(s)) { await sleep(300); continue; }   // there may be another (two Heralds)
      const mullMine = s && s.status === "mulligan" && s.mull && !s.mull.myDone;
      const over = s && s.status !== "playing" && s.status !== "mulligan";
      if (s && (over || mullMine || mine(s)))
        return { turn: s.turnNumber, cur: s.currentPlayer === s.viewingAs, prompts: (s.prompts || []).length,
                 status: s.status, winner: s.winner, lore: [s.me.lore, s.opp.lore] };
      await sleep(400);
    }
    return "timeout";
  };

  const buttons = () => [...document.querySelectorAll("button")].filter(b => vis(b) && !b.disabled);
  // the "yes" of a yes/no panel: its label depends on the card (1インク支払って引く / 1インク支払って選ぶ / はい ...)
  const YES = /支払って|^はい$|^解決$|^使う|^Yes/;
  async function clickYes() {
    const b = buttons().filter(b => YES.test(b.textContent.trim()));
    if (!b.length) return { n: 0 };
    b[b.length - 1].click();
    await sleep(1200);
    return { n: b.length, label: b[b.length - 1].textContent.trim() };
  }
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
        const r = w === "decline" ? await window.__btn("断る") : await clickYes();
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

  // __go(): the whole sure part of the last advice (steps[0..do_now)) in one call, prompts included.
  // __lorcanaRun stops at every prompt; when the advice's next step is a "選択" with a plain answer
  // (Maurice draw = pay, decline = 断る, resolve = 解決), answer it here and go on with the
  // rest, so lorcana_advise is called again only at do_now, a draw, a choice of card, or an error.
  // the targets a step names, in the order the game asks for them
  const targetsOf = s => [s.targetInstanceId, s.locationInstanceId].filter(Boolean);
  const nextTarget = s => targetsOf(s)[s._tq || 0] || null;
  async function clickTarget(s) {
    const id = nextTarget(s);
    s._tq = (s._tq || 0) + 1;
    if (!id || !window.__clickCard(id)) return false;
    await sleep(900);
    const cb = buttons().find(b => /^確定/.test(b.textContent.trim()));
    if (cb) { cb.click(); await sleep(900); }
    return true;
  }

  async function activate(stp) {
    const rows0 = await window.__hoverPop(stp.cardInstanceId);
    if (!Array.isArray(rows0)) return rows0;
    const els = [...document.querySelectorAll("[data-radix-popper-content-wrapper]")].filter(vis)
      .flatMap(w => [...w.querySelectorAll("button, .cursor-pointer")].filter(vis));
    const ab = els.filter(e => /^\[/.test(e.textContent.trim()) || /起動|Activate/.test(e.textContent));
    const row = ab.length === 1 ? ab[0] : els.length === 1 ? els[0] : null;
    if (!row) return "能力の行が決まらない: " + els.map(e => e.textContent.trim().slice(0, 12)).join(" | ");
    clickCard(row);
    await sleep(900);
    for (let k = 0; k < 3 && nextTarget(stp); k++) {
      const lp = (st().prompts || []).slice(-1)[0];
      if (!lp || lp.type !== "select_target") break;
      if (!(await clickTarget(stp))) return "対象が見えない";
    }
    return null;
  }
  const exerted = (s, id) => !!(s && id && (s.me.field || []).some(c => c.i === id && c.ex));
  // 全部でクエスト: the button beside 取り消す whose label is the number of characters that can quest
  function questAllButton() {
    const b = buttons().find(b => /^\d+$/.test(b.textContent.trim()) &&
                                  b.parentElement && /取り消す/.test(b.parentElement.textContent));
    return b ? { el: b, n: +b.textContent.trim() } : null;
  }

  window.__go = async function (opts) {
    let adv = (opts && opts.advice) || (await (await fetch(base() + "/advice")).json()).advice;
    if (opts && opts.advice) { opts = { ...opts }; delete opts.advice; }
    if (!adv || adv.kind !== "turn") return { stopped: "ターンの助言ではない", kind: adv && adv.kind };
    const end = adv.do_now != null ? adv.do_now : adv.steps.length;
    // opts.from: go on with the same advice from step `from` (after answering a prompt by hand)
    let i = (opts && opts.from) || 0;
    opts = opts && opts.from != null ? Object.fromEntries(Object.entries(opts).filter(([k]) => k !== "from")) : opts;
    const log = [];
    for (let guard = 0; guard < 30 && i < end; guard++) {
      // a reveal (Diablo - Maleficent's Spy shows the opponent's hand) covers the board until 閉じる
      const close = buttons().find(b => b.textContent.trim() === "閉じる");
      if (close) { close.click(); await sleep(500); }
      const s0 = st();
      const p0 = ((s0 && s0.prompts) || []).length;
      if (p0) {   // a prompt: the advice's step i must be the answer to it
        const lastP = s0.prompts[s0.prompts.length - 1];
        const prev = adv.steps[i - 1];
        // a target to click (a song or action played in the previous step names it: the
        // character, then the location for a move such as Touch the Sky)
        if (lastP.type === "select_target" && prev && nextTarget(prev)) {
          if (!(await clickTarget(prev))) { log.push("対象が見えない"); break; }
          log.push("対象を選んだ");
          continue;
        }
        const step = adv.steps[i];
        if (!step || step.op !== "選択") { log.push("選択が出たが助言に答えが無い（lorcana_advise）"); break; }
        if (step.find_by_name) { log.push("選択(IDの無い札): lorcana_advise"); break; }
        // cards to pick, in the order the game asks: a song from the discard (Ursula's replay),
        // then its target, then a location; or one card (Max Goof's song, a field target)
        const picks = [step.songInstanceId, step.targetInstanceId, step.locationInstanceId].filter(Boolean);
        if (picks.length && step.answer !== "decline") {
          if (lastP.type === "select_trigger") { const r0 = await window.__btn("解決"); if (!r0.n) { log.push("解決が無い"); break; } continue; }
          if (lastP.type === "boolean") { const r0 = await clickYes(); if (!r0.n) { log.push("はいのボタンが無い"); break; } continue; }
          step._cq = step._cq || 0;
          if (step._cq >= picks.length) { log.push("選ぶ札が足りない: " + lastP.type); break; }
          const id = picks[step._cq++];
          if (lastP.type === "select_card") {
            const pr = await window.__pick(id);
            if (pr.error) { const s2 = st(); if (((s2 && s2.prompts) || []).length >= p0) { log.push("選べない: " + pr.error); break; } }
          } else if (lastP.type === "select_target") {
            if (!window.__clickCard(id)) { log.push("対象が見えない"); break; }
            await sleep(900);
            const cb = buttons().find(b => /^確定/.test(b.textContent.trim()));
            if (cb) { cb.click(); await sleep(900); }
          } else { log.push("選択 " + lastP.type + "（lorcana_advise で答える）"); break; }
          log.push("札を選んだ");
          const s3 = st(), l3 = ((s3 && s3.prompts) || []).slice(-1)[0];
          if (!l3 || step._cq >= picks.length || !/^select_(card|target)$/.test(l3.type)) i++;
          continue;
        }
        const w = step.answer === "decline" ? "decline" : step.pending_kind === "maurice" ? "pay" : "resolve";
        const last = s0.prompts[s0.prompts.length - 1];
        let r;
        if (last.type === "select_trigger" && w !== "decline") r = await window.__btn("解決");
        else if (last.type === "boolean") r = w === "decline" ? await window.__btn("断る") : await clickYes();
        else if (last.type === "select_trigger") r = await window.__btn("断る");
        else { log.push("選択 " + last.type + "（lorcana_advise で答える）"); break; }
        if (!r.n) { log.push("ボタンが無い: " + w); break; }
        // a trigger resolved into its yes/no: the same advice step answers that one
        const s1 = st(), l1 = ((s1 && s1.prompts) || []).slice(-1)[0];
        if (last.type === "select_trigger" && l1 && l1.type === "boolean") continue;
        log.push({ resolve: "解決", pay: "支払って解決", decline: "断る" }[w] || w);
        i++;
        continue;
      }
      // a planned quest whose character is already exerted has been done (by 全部でクエスト)
      if (adv.steps[i].op === "クエスト" && exerted(s0, adv.steps[i].cardInstanceId)) { i++; continue; }
      // an activated ability (a location's move, an item): hover the card, click its ability row,
      // then the targets it asks for (character, then location)
      if (adv.steps[i].op === "起動") {
        const stp = adv.steps[i];
        if (!stp.cardInstanceId) { log.push("できなかった: IDの無い札がある（局面を取り直す）"); break; }
        const e = await activate(stp);
        if (e) { log.push("起動できない: " + e); break; }
        log.push("起動");
        i++;
        continue;
      }
      // run steps i..(next 選択 / 起動 or end) on screen
      let j = i;
      while (j < end && adv.steps[j].op !== "選択" && adv.steps[j].op !== "起動") j++;
      if (j === i) { i++; continue; }   // a 選択 with no prompt showing: skip (already answered)
      // every character that can quest quests now: one click on 全部でクエスト. A quest
      // trigger stops it there; the loop answers the prompt and quests the rest one by one
      let q = i;
      while (q < j && adv.steps[q].op === "クエスト") q++;
      const qa = questAllButton();
      if (q - i >= 2 && qa && qa.n === q - i && !adv.steps[i]._qa) {
        adv.steps[i]._qa = true;
        qa.el.click();
        await sleep(700);
        const cf = buttons().find(b => /クエスト/.test(b.textContent) && b !== qa.el &&
                                       b.closest('[role="dialog"],[role="alertdialog"]'));
        if (cf) cf.click();
        await sleep(1500);
        log.push("全部でクエスト(" + (q - i) + ")");
        continue;
      }
      const part = { ...adv, steps: adv.steps.slice(i, j), do_now: j - i };
      const r = await window.__lorcanaRun(part, opts);
      log.push(r.stopped || r.done + "手打った");
      i += r.done || 0;
      if (r.stopped && !/選択待ち/.test(r.stopped) && !/ここまで実行/.test(r.stopped)) break;
      if (r.done === part.steps.length && j === end) break;
      if (!r.done && !/選択待ち/.test(r.stopped || "")) break;
    }
    // the last step played may still wait for its targets (do_now ends right after a song/action)
    for (let k = 0; k < 3; k++) {
      const sT = st(), lp = ((sT && sT.prompts) || []).slice(-1)[0], prev = adv.steps[i - 1];
      if (!(lp && lp.type === "select_target" && prev && nextTarget(prev))) break;
      if (!(await clickTarget(prev))) { log.push("対象が見えない"); break; }
      log.push("対象を選んだ");
    }
    await sleep(400);
    const s = st();
    const dlg = s && s.currentPlayer === s.viewingAs &&
      [...document.querySelectorAll('[role="alertdialog"],[role="dialog"]')].find(vis);
    const ok = dlg && [...dlg.querySelectorAll("button")].find(b => /ターンを終了|End Turn/.test(b.textContent));
    if (ok) { ok.click(); await sleep(800); }
    const s2 = st();
    return { did: i, of: end, total: adv.steps.length, log, cur: s2 && s2.currentPlayer === s2.viewingAs,
             prompts: promptsOf(s2), lore: s2 ? [s2.me.lore, s2.opp.lore] : null, status: s2 && s2.status };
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

  // lorcana_advise's choose_names (priority order, English names = img alt): click the first
  // one shown in the open panel, confirm, then confirm the order of the rest (order_cards).
  // None shown: スキップ.
  window.__pickBest = async function (names) {
    const dlg = [...document.querySelectorAll('[role="dialog"]')].find(vis) || document;
    const cards = [...dlg.querySelectorAll("[data-fanned-card-id]")].filter(vis)
      .map(e => ({ id: e.getAttribute("data-fanned-card-id"), alt: (e.querySelector("img") || {}).alt }));
    const pick = (names || []).map(n => cards.find(c => c.alt === n)).find(Boolean);
    const r = pick ? await window.__pick(pick.id) : await window.__btn("スキップ");
    const last = ((st() || {}).prompts || []).slice(-1)[0];
    const o = last && last.type === "order_cards" ? await window.__btn("順番を確定") : null;
    return { shown: cards.map(c => c.alt), picked: pick ? pick.alt : null, r, order: o && o.n };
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

  // ------------------------------------------------------------ auto mode (Bot games only)
  // __auto({port}) plays a whole Bot game in the page: it asks the bridge (POST /advise with the
  // state) and plays the answer, until the game ends or it meets something it cannot do (then it
  // stops and says why in __autoStatus()). Never in a game against a person: it runs only while
  // the game says isBotGame and not isMatchmaking, and the bridge refuses any other state too.
  // __autoWait(ms) waits for it to stop (or ms) and returns the status, for one cheap call.
  // wait until the game state stops changing (an effect resolves over several updates: Teeth and
  // Ambitions showed the payer's damage before the target's, and advice on that half state was
  // wrong by 0.5 of win estimate). Stable for `quiet` ms, at most `max` ms.
  async function settle(quiet, max) {
    quiet = quiet || 900; max = max || 4000;
    const keyOf = s => s ? JSON.stringify([s.stateVersion, (s.prompts || []).length, s.me.field.map(c => [c.i, c.dmg, c.ex]),
                                           s.opp.field.map(c => [c.i, c.dmg, c.ex]), s.me.lore, s.opp.lore]) : "";
    const t0 = Date.now();
    let k = keyOf(st()), since = Date.now();
    while (Date.now() - t0 < max) {
      await sleep(150);
      const k2 = keyOf(st());
      if (k2 !== k) { k = k2; since = Date.now(); } else if (Date.now() - since >= quiet) return true;
    }
    return false;
  }
  window.__settle = settle;

  let auto = null;
  const base = () => "http://127.0.0.1:" + ((auto && auto.port) || 8765);
  async function askAdvice(s) {
    // never wait silently: a stuck bridge (12/12, 30 min) let duels.ink end the game for inactivity
    const ac = new AbortController(), timer = setTimeout(() => ac.abort(), 90000);
    let r;
    try {
      r = await fetch(base() + "/advise", { method: "POST", headers: { "Content-Type": "application/json" },
                                            body: JSON.stringify(s), signal: ac.signal });
    } catch (e) {
      throw new Error(ac.signal.aborted ? "助言が90秒返らない（橋渡しを確かめる）" : String(e));
    } finally { clearTimeout(timer); }
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.status);
    return j.advice;
  }
  // a prompt's answer (kind=prompt): triggers, yes/no, a card to pick (by id or by name)
  async function answerPrompt(a, s) {
    const p = (s.prompts || []).slice(-1)[0];
    if (!p) return "選択が無い";
    const dec = a.answer === "decline";
    if (p.type === "order_cards") return (await window.__btn("順番を確定")).n ? null : "順番を確定が無い";
    if (p.type === "select_trigger") return (await window.__btn(dec ? "断る" : "解決")).n ? null : "解決/断るが無い";
    if (p.type === "boolean") return (dec ? await window.__btn("断る") : await clickYes()).n ? null : "はい/断るが無い";
    if (a.choose_names || a.choose_name) {
      const r = await window.__pickBest(a.choose_names || [a.choose_name]);
      return r && (r.picked || r.r) ? null : "札を選べない(名前)";
    }
    const ids = [].concat(a.choose || []).filter(Boolean);
    if (ids.length && p.type === "select_card") { const r = await window.__pick(ids.length > 1 ? ids : ids[0]); return r.error ? "札を選べない: " + r.error : null; }
    if (ids.length && p.type === "select_target") {
      for (const id of ids) { if (!window.__clickCard(id)) return "対象が見えない"; await sleep(700); }
      const cb = buttons().find(b => /^確定/.test(b.textContent.trim()));
      if (cb) { cb.click(); await sleep(900); }
      return null;
    }
    if (dec) return (await window.__btn("断る")).n || (await window.__btn("スキップ")).n ? null : "断るが無い";
    return "手で答える選択: " + p.type + " / " + (a.say || "");
  }

  window.__autoStatus = () => auto && { on: auto.on, stopped: auto.stopped, game: auto.game, turn: auto.turn,
    lore: auto.lore, moves: auto.moves, adviseCalls: auto.calls, log: auto.log.slice(-6) };
  window.__autoStop = () => { if (auto) auto.on = false; return "stopping"; };
  window.__autoWait = async function (ms) {
    const t0 = Date.now();
    while (auto && auto.on && Date.now() - t0 < (ms || 38000)) await sleep(500);
    return window.__autoStatus();
  };
  window.__auto = function (opts) {
    if (auto && auto.on) return "already running";
    auto = { on: true, stopped: null, port: (opts && opts.port) || 8765, log: [], moves: 0, calls: 0,
             game: null, turn: null, lore: null };
    const note = m => { auto.log.push((auto.turn != null ? "T" + auto.turn + " " : "") + m); if (auto.log.length > 60) auto.log.shift(); };
    const stop = m => { auto.on = false; auto.stopped = m; note("止まった: " + m); };
    (async () => {
      let lastKey = null, same = 0;
      while (auto.on) {
        try {
          const s = st();
          if (!s) { await sleep(600); continue; }
          if (!(s.bot === true && s.mm === false)) { stop("Bot 戦ではないので自動では打たない"); break; }
          auto.game = s.id; auto.turn = s.turnNumber; auto.lore = [s.me.lore, s.opp.lore];
          if (s.status !== "playing" && s.status !== "mulligan") { stop("試合終了 " + (s.winner === s.viewingAs ? "勝ち" : "負け") + " " + auto.lore.join("-")); break; }
          const mull = s.status === "mulligan" && s.mull && !s.mull.myDone;
          if (!mull && !mine(s)) { await autoTrigger(s); await sleep(400); continue; }
          // no progress on the same state three times: stop rather than loop
          const key = s.stateVersion + ":" + (s.prompts || []).length;
          same = key === lastKey ? same + 1 : 0;
          lastKey = key;
          if (same >= 3) { stop("同じ局面で進まない（" + (auto.log.slice(-1)[0] || "") + "）"); break; }
          await settle();
          const sNow = st();
          if (!sNow) continue;
          auto.calls++;
          const a = await askAdvice(sNow);
          if (!a || a.kind === "error") { stop("助言エラー: " + (a && a.say)); break; }
          if (a.kind === "mulligan") {
            const r = await window.__mull(a);
            note("マリガン " + (a.put_back || []).length + "枚戻し");
            if (typeof r === "string" || (r && r.error)) { stop("マリガン: " + JSON.stringify(r)); break; }
          } else if (a.kind === "turn") {
            const g = await window.__go({ advice: a });
            auto.moves += g.did || 0;
            note((a.win_estimate != null ? "見込み" + a.win_estimate + " " : "") + g.log.join(" / "));
            // a step the page cannot play: stop at once (never go on past it: the AI's plan is followed whole)
            const bad = g.log.find(x => /別コスト|手で|できない|見えない|選べない|反応しない|ボタンが無い|足りない/.test(x));
            if (bad) { stop(bad + "（次の手: " + ((a.steps[g.did] || a.steps[0] || {}).text || "") + "）"); break; }
          } else if (a.kind === "prompt") {
            const e = await answerPrompt(a, sNow);
            note("選択: " + (a.say || a.answer || "").slice(0, 60));
            if (e) { stop(e); break; }
          } else {
            await sleep(500);
          }
          await sleep(300);
        } catch (e) {
          stop("エラー: " + e.message);
          break;
        }
      }
    })();
    return "auto on (port " + auto.port + ")";
  };
  return "lorcana helpers ready";
})();
