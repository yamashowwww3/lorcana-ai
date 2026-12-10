// Export of match history and mulligan analytics from app.kamishow.com.
//
// Run it in the browser console (F12 → Console) on https://app.kamishow.com while
// logged in. It only reads (GET) and downloads one file: kamishow_export.json.
// Player names (opponents and yours) are removed before the file is written.
//
// Do NOT commit the file to this repository (it is public). Hand it over directly.
(async () => {
  const API = "https://api.kamishow.com/api/v1";
  const SEASON_IDS = ["cfbb8b2f-50cb-43db-814a-29c7d61b529f"];   // the season(s) to export; [] for all
  const PAGE = 100;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function get(path) {
    for (let tries = 0; ; tries++) {
      const r = await fetch(API + path, { credentials: "include", headers: { Accept: "application/json" } });
      if (r.ok) return r.json();
      if (r.status === 429 && tries < 5) { await sleep(2000 * (tries + 1)); continue; }
      throw new Error(`${path}: HTTP ${r.status}`);
    }
  }
  // the first array of objects carrying `key` anywhere in a response
  function findArray(o, key, depth = 0) {
    if (!o || typeof o !== "object" || depth > 5) return null;
    if (Array.isArray(o)) return o.length && o[0] && typeof o[0] === "object" && key in o[0] ? o : null;
    for (const v of Object.values(o)) { const a = findArray(v, key, depth + 1); if (a) return a; }
    return null;
  }
  // ---- names to remove (collected first, then scrubbed everywhere)
  const NAME_KEYS = new Set(["opponent_display_name", "display_name", "displayName", "user_name", "username",
                             "player_name", "playerName", "email", "avatar_url", "avatar_fallback", "avatarUrl"]);
  const names = new Set();
  function collect(o) {
    if (Array.isArray(o)) return o.forEach(collect);
    if (!o || typeof o !== "object") return;
    for (const [k, v] of Object.entries(o)) {
      if (NAME_KEYS.has(k) && typeof v === "string" && v.length >= 2) names.add(v);
      else collect(v);
    }
  }
  function scrub(o) {
    if (Array.isArray(o)) return o.map(scrub);
    // a whole value equal to a name only: replacing inside other strings broke card names and ids
    // (a two-letter name turned "Friends on the Other Side" into "...Other PLAYERde")
    if (typeof o === "string") return names.has(o) ? "PLAYER" : o;
    if (!o || typeof o !== "object") return o;
    const out = {};
    for (const [k, v] of Object.entries(o)) {
      if (NAME_KEYS.has(k) || k === "comments") continue;
      out[k] = scrub(v);
    }
    return out;
  }

  const out = { exported_at: new Date().toISOString(), season_ids: SEASON_IDS, history: [], details: {}, analytics: {} };
  // ---- history list
  for (let page = 1; page < 200; page++) {
    const q = new URLSearchParams({ page, page_size: PAGE });
    for (const s of SEASON_IDS) q.append("season_ids", s);
    const r = await get(`/history?${q}`);
    const items = findArray(r, "started_at") || [];
    out.history.push(...items);
    console.log(`history page ${page}: ${items.length}`);
    if (items.length < PAGE) break;
    await sleep(300);
  }
  // ---- each game's detail (the replay, if the site keeps one)
  for (const [i, h] of out.history.entries()) {
    try { out.details[h.id] = await get(`/history/${encodeURIComponent(h.id)}`); }
    catch (e) { out.details[h.id] = { error: String(e) }; }
    if (i % 25 === 0) console.log(`details ${i}/${out.history.length}`);
    await sleep(200);
  }
  // ---- mulligan analytics and the season statistics
  try {
    const seasons = await get(`/analytics/seasons`);
    out.analytics.seasons = seasons;
    const keys = new Set([seasons?.data?.current_season_key,
                          ...((seasons?.data?.seasons || []).map((s) => s.key || s.season_key))].filter(Boolean));
    for (const key of keys) {
      const a = (out.analytics[key] = { configurations: null, results: {}, statistics: {} });
      try {
        a.configurations = await get(`/analytics/mulligan-configurations?${new URLSearchParams({ seasonKey: key })}`);
        const confs = findArray(a.configurations, "deck_colors") || [];
        for (const c of confs) {
          try {
            a.results[c.id] = await get(`/analytics/mulligan-configurations/${encodeURIComponent(c.id)}/results?` +
                                        new URLSearchParams({ seasonKey: key, view: "analysis" }));
          } catch (e) { a.results[c.id] = { error: String(e) }; }
          await sleep(200);
        }
      } catch (e) { a.configurations = { error: String(e) }; }
      for (const tier of ["all", "ALL", ""]) {
        try { a.statistics[tier || "none"] = await get(`/analytics/statistics?${new URLSearchParams({ seasonKey: key, ratingTier: tier })}`); break; }
        catch (e) { a.statistics[tier || "none"] = { error: String(e) }; }
      }
      console.log(`analytics ${key}: ${Object.keys(a.results).length} mulligan configurations`);
    }
  } catch (e) { out.analytics.error = String(e); }

  collect(out);
  const clean = scrub(out);
  clean.names_removed = names.size;
  const blob = new Blob([JSON.stringify(clean)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "kamishow_export.json";
  document.body.appendChild(a); a.click(); a.remove();
  console.log(`done: ${out.history.length} games, ${names.size} names removed, ${(blob.size / 1e6).toFixed(1)} MB`);
})();
