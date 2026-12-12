"""MCP server: the Lorcana AI as tools for Claude, to play on duels.ink.
Decks: ES (Emerald/Steel), RS (Ruby/Sapphire), AE (Amber/Emerald) and AR
(Amber/Ruby), in any pairing; found from the cards seen. Any other card is a
stand-in (its numbers and keywords; its effect not played), and an opponent
outside the four decks gets the closest real-world list (data/meta/).

Tools
  lorcana_advise(state, opp_deck)  what to do now: mulligan / my turn's moves / the answer to a prompt.
                         state = the duels.ink game as JSON (what duels/extract.js returns),
                         or empty to use the latest state the page sent to the bridge.
                         opp_deck = ES/RS/AE/AR, or part of a real-world deck's name
                         (e.g. "Steelsong"), if known before the opponent shows a card.
  lorcana_check(state)   engine's legal moves vs duels.ink's availableActions (debugging)
  lorcana_status()       model in use, bridge, games logged

Bridge (optional, saves tokens): the server also listens on
http://127.0.0.1:8765 (GET /extract.js serves the page script for a one-line
loader, see the top of extract.js). duels/extract.js, once run in the game tab with
`__lorcanaBridge()`, posts every new state there, so Claude only calls
lorcana_advise() without passing the state. GET /advice returns the last
advice, which `__lorcanaRun()` in the page plays (its sure steps, up to the
first branch).

Every state and advice is logged to duels/logs/<gameId>.jsonl.

Run (Claude desktop config, see duels/MCP.md):
  python duels/mcp_server.py            (stdio)
  python duels/mcp_server.py --test F   (advice for a saved state, no MCP)
"""
import json
import os
import sys
import threading
import time
import faulthandler
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import advisor  # noqa: E402
import convert as C  # noqa: E402

PORT = int(os.environ.get("LORCANA_BRIDGE_PORT", "8765"))
# a wider search than self-play (8,4,3,0): +2 to +11 points of win rate by deck (analysis/headroom4_h1.json),
# 1.8 s a decision at the median, 6.5 s at most on the logged AR games
SEARCH = os.environ.get("LORCANA_SEARCH", "12,6,6,0")
LOGS = os.path.join(HERE, "logs")
_ADV = None
_LATEST = {"state": None, "t": None, "advice": None}
_LOCK = threading.Lock()
_ADVISE_LOCK = threading.Lock()   # one search at a time (MCP tool and POST /advise share the advisor)


def adv():
    global _ADV
    if _ADV is None:
        _ADV = advisor.Advisor(SEARCH)
    return _ADV


def log(st, out):
    try:
        os.makedirs(LOGS, exist_ok=True)
        gid = (st.get("id") if isinstance(st, dict) else None) or "unknown"
        with open(os.path.join(LOGS, f"{gid}.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "state": st, "advice": out}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _parse(state):
    if state in (None, "", {}):
        with _LOCK:
            st = _LATEST["state"]
        if st is None:
            raise ValueError("局面がありません: state に duels/extract.js の結果を渡すか、"
                             "ページで __lorcanaBridge() を実行してください")
        return st
    if isinstance(state, str):
        state = json.loads(state)
    return state


def advise(state=None, opp_deck=None):
    try:
        st = _parse(state)
        out = adv().advise(st, opp_deck or None)
        C.save_learned()      # definitionId -> card learned from names (duels/idmap.json)
    except C.UnsupportedCard as e:
        out = {"kind": "error", "say": f"カード一覧にないカードがあります: {e}。"
                                       "tools/meta_snapshot.py でカード一覧（data/cards_db.json）を取り直してください。"}
        st = state if isinstance(state, dict) else None
    except Exception as e:   # noqa: BLE001  (the tool must answer, not crash)
        out = {"kind": "error", "say": f"{type(e).__name__}: {e}"}
        st = state if isinstance(state, dict) else None
    if isinstance(st, dict):
        cst = C.compact(st) if st.get("v") != 1 else st
        log(cst, out)
        # which game and turn the advice is for (__lorcanaRun refuses a stale one)
        out = dict(out, game=cst.get("id"), turnNumber=cst.get("turnNumber"), stateVersion=cst.get("stateVersion"))
    if out.get("steps"):
        out = dict(out, steps=[{k: v for k, v in s.items() if k != "_used"} for s in out["steps"]])
    with _LOCK:
        _LATEST["advice"] = out
    return out


def check(state=None):
    try:
        return {"mismatch": C.check(_parse(state))}
    except Exception as e:   # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def status():
    with _LOCK:
        st, t = _LATEST["state"], _LATEST["t"]
    return {"model": advisor.model_path(), "model_four_decks": advisor.model4_path(), "search": SEARCH,
            "bridge_port": PORT,
            "bridge_last_state": None if st is None else {
                "game": st.get("id"), "stateVersion": st.get("stateVersion"),
                "seconds_ago": round(time.time() - t, 1)},
            "logged_games": len(os.listdir(LOGS)) if os.path.isdir(LOGS) else 0}


# ------------------------------------------------------------------ bridge
class Bridge(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def do_OPTIONS(self):   # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):   # noqa: N802
        kind = "application/json"
        path = self.path.split("?")[0]
        if path == "/advice":     # the last advice, for __lorcanaRun() in the page
            with _LOCK:
                body = json.dumps({"advice": _LATEST["advice"]}, ensure_ascii=False).encode()
        elif path == "/extract.js":   # the page scripts (extract.js, then helpers.js), so the game tab
            parts = []                # loads them with a one-line fetch
            for name in ("extract.js", "helpers.js"):
                p = os.path.join(HERE, name)
                if os.path.exists(p):
                    with open(p, encoding="utf-8") as f:
                        parts.append(f.read())
            body = (";\n".join(parts) + ";\n'lorcana extract + helpers ready'\n").encode("utf-8")
            kind = "application/javascript; charset=utf-8"
        else:
            body = json.dumps(status(), ensure_ascii=False).encode()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):   # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        path = self.path.split("?")[0]
        try:
            st = json.loads(self.rfile.read(n).decode("utf-8"))
            with _LOCK:
                _LATEST["state"], _LATEST["t"] = st, time.time()
            if path == "/advise":
                # auto mode (__auto in helpers.js) asks here: Bot games only. Never a game
                # against a person (ranked, matchmaking or friend): see analysis/handoff_pc.md
                if not (isinstance(st, dict) and st.get("bot") is True and st.get("mm") is False):
                    code, body = 403, json.dumps({"error": "自動モードは Bot 戦だけ（bot=true, mm=false の局面が要る）"},
                                                 ensure_ascii=False).encode()
                else:
                    with _ADVISE_LOCK:
                        # the state asked about, kept before the search (one that never returns is not logged)
                        with open(os.path.join(HERE, "logs", "last_advise_state.json"), "w", encoding="utf-8") as f:
                            json.dump(st, f, ensure_ascii=False)
                        # 12/12 a POST /advise waited 30 min with no CPU: if one runs past 100 s,
                        # every thread's stack goes to stderr, to see where it waits
                        faulthandler.dump_traceback_later(100, repeat=True)
                        try:
                            out = advise(st)
                        finally:
                            faulthandler.cancel_dump_traceback_later()
                    code, body = 200, json.dumps({"advice": out}, ensure_ascii=False).encode()
            else:
                code, body = 200, b'{"ok":true}'
        except (ValueError, UnicodeDecodeError) as e:
            code, body = 400, json.dumps({"error": str(e)}).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):   # stdout belongs to MCP: keep quiet
        pass


def start_bridge():
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Bridge)
    except OSError as e:
        print(f"bridge not started: {e}", file=sys.stderr)
        return None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ------------------------------------------------------------------ MCP
def build_server():
    try:
        from mcp.server.mcpserver import MCPServer as Server   # mcp 2.x
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server       # mcp 1.x
    server = Server("lorcana")

    @server.tool()
    def lorcana_advise(state: str = "", opp_deck: str = "") -> dict:
        """Lorcana AI for a duels.ink game: what to do now. Decks: ES (Emerald/Steel),
        RS (Ruby/Sapphire), AE (Amber/Emerald), AR (Amber/Ruby), in any pairing.

        state: the JSON returned by duels/extract.js's __lorcanaState() in the game tab
        (or the raw duels.ink `game` object). Leave empty if __lorcanaBridge() runs in
        the tab: the latest state is used.

        Returns kind = mulligan | turn | prompt | wait | over | error, with `say`
        (what to do, in Japanese). For kind=turn: `steps` (each with op, card names,
        instanceIds, `how` to do it on screen, and the duels.ink action JSON) and
        `do_now` = how many steps to play before calling again (after a draw the
        rest of the plan changes); __lorcanaRun() in the game tab plays them.
        Call again after those steps, after every prompt, and at the start of
        each of your turns. For kind=prompt: `answer` (resolve / decline /
        manual), and `choose` (instanceId to click), `choose_name` (a card in
        my deck, by English name: the img alt of the fanned cards) or
        `number` (the number to pick), then the confirm button.

        Cards outside the four decks are played as stand-ins (numbers and keywords,
        effect ignored); the answer then has `proxy_cards` and a warning.

        opp_deck: ES, RS, AE or AR, or part of a real-world deck's name (e.g.
        "Steelsong", "サファイア/スティール") when the opponent's deck is known before it
        shows a card (else the AI assumes ES<->RS, AE<->AR); kept for the game."""
        with _ADVISE_LOCK:
            return advise(state, opp_deck)

    @server.tool()
    def lorcana_check(state: str = "") -> dict:
        """Compares the AI engine's legal moves with duels.ink's availableActions
        for the current state (lists differences; empty = they agree)."""
        return check(state)

    @server.tool()
    def lorcana_status() -> dict:
        """Model in use, bridge state, number of games logged."""
        return status()

    return server


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--test":
        print(json.dumps(advise(json.load(open(sys.argv[2], encoding="utf-8"))), ensure_ascii=False, indent=1))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--bridge":   # the bridge alone (auto mode), no MCP:
        global PORT                                      # python duels/mcp_server.py --bridge [port]
        if len(sys.argv) > 2:
            PORT = int(sys.argv[2])
        if start_bridge() is None:
            sys.exit(1)
        print(f"bridge on http://127.0.0.1:{PORT}", file=sys.stderr)
        while True:
            time.sleep(3600)
    start_bridge()
    build_server().run("stdio")


if __name__ == "__main__":
    main()
