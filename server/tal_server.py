#!/usr/bin/env python3
"""
tal_server.py - server locale per il bot "alla Tal".

Ascolta solo su 127.0.0.1:8188 e risponde a:
    GET  /health                      -> stato motore
    GET  /analyze?fen=...             -> analisi JSON
    POST /analyze  {"fen": "...", "multipv": 6, "time": 1.5, "tolerance": 90}
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tal_engine import TalEngine  # noqa: E402

ENGINE: TalEngine | None = None
START_TS = time.time()
REQ_COUNT = 0
COUNT_LOCK = threading.Lock()

DEMO_PAGE = """<!doctype html><html lang="it"><head><meta charset="utf-8">
<title>Tal Overlay - banco di prova</title>
<style>
  body { margin:0; background:#161a22; color:#dfe3ec; font-family:system-ui,sans-serif; }
  #wrap { padding:24px; }
  wc-chess-board { position:relative; display:block; width:560px; height:560px; background:#7a8fb0; }
  .piece { position:absolute; width:12.5%; height:12.5%; border-radius:50%;
    box-shadow: inset 0 0 0 2px rgba(0,0,0,.35); }
  wc-chess-board::before { content:""; position:absolute; inset:0;
    background-image: linear-gradient(45deg,#8ea3c2 25%,transparent 25%,transparent 75%,#8ea3c2 75%),
                      linear-gradient(45deg,#8ea3c2 25%,transparent 25%,transparent 75%,#8ea3c2 75%);
    background-size: 25% 25%; background-position: 0 0, 12.5% 12.5%; opacity:.55; }
  .coords { position:absolute; inset:0; }
</style></head><body><div id="wrap">
<h2 style="margin:0 0 12px">Banco di prova overlay (scacchiera finta, stessa origine del server)</h2>
<div id="board-layout-player-bottom" class="board-layout-player-bottom">
  <div class="cc-user-block __ME__"><span>io</span></div>
</div>
<wc-chess-board id="board-demo"><svg class="coordinates" viewBox="0 0 8 8">
  <text x="0.2" y="0.8" font-size="0.6">8</text><text x="0.2" y="7.8" font-size="0.6">1</text>
</svg></wc-chess-board>
<ul class="vertical-move-list">__PLIES__</ul>
<script>__GAMEFAKE__</script>
<script>
const FEN = "__FEN__";
const board = document.getElementById('board-demo');
const rows = FEN.split(' ')[0].split('/');
rows.forEach((row, i) => {
  let f = 1;
  for (const ch of row) {
    if (/[1-8]/.test(ch)) { f += parseInt(ch, 10); continue; }
    const d = document.createElement('div');
    const color = ch === ch.toUpperCase() ? 'w' : 'b';
    d.className = 'piece ' + color + ch.toLowerCase() + ' square-' + f + (8 - i);
    d.style.background = color === 'w' ? '#f2f4f8' : '#2b3550';
    d.style.zIndex = 2;
    d.style.left = ((f - 1) * 12.5) + '%';
    d.style.top = ((i) * 12.5) + '%';
    board.appendChild(d);
    f++;
  }
});
</script></div></body></html>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle_one_request(self):
        """Un client che chiude a meta' richiesta (scheda chiusa, AbortController
        del browser, curl con timeout) non deve stampare un traceback: il
        servizio e' sano e quell'output fa solo credere che sia rotto."""
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        # Chrome: una pagina pubblica (https://chess.com) che chiama 127.0.0.1
        # passa dal Private Network Access -> serve il permesso esplicito.
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _write(self, body: bytes):
        """Scrive la risposta; un client sparito non e' un errore del server."""
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self._write(body)

    def log_message(self, fmt, *args):  # silenzioso ma utile quando serve
        if os.environ.get("TAL_VERBOSE"):
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        global REQ_COUNT
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/health", "/"):
            maia = ENGINE.maia if ENGINE else None
            return self._json(
                200,
                {
                    "ok": ENGINE is not None,
                    "engine": "stockfish",
                    "uptime_s": int(time.time() - START_TS),
                    "requests": REQ_COUNT,
                    "maia": {
                        "enabled": maia is not None,
                        "ready": bool(maia and maia.ready),
                        "loading": bool(maia and maia.loading),
                        "load_s": maia.load_s if maia else None,
                        "error": maia.error if maia else None,
                    },
                },
            )
        if u.path == "/tal-overlay.user.js":
            # cosi' Tampermonkey la installa direttamente da qui
            us = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "userscript", "tal-overlay.user.js")
            if os.path.exists(us):
                src = open(us, "r", encoding="utf-8").read()
                # Se lo script viene scaricato da un altro dispositivo (telefono via
                # Tailscale o LAN) pre-imposta quell'indirizzo nel campo SRV, così
                # l'utente non deve digitare l'IP a mano nel pannello.
                host = (self.headers.get("Host") or "").strip()
                if host and not host.startswith(("127.0.0.1", "localhost", "[::1]", "::1")):
                    src = src.replace(
                        "let SRV = 'http://127.0.0.1:8188';",
                        f"let SRV = 'http://{host}';",
                        1,
                    )
                body = src.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._cors()
                self._write(body)
                return
            return self._json(404, {"error": "userscript non generato: lancia tools/build_userscript.py"})
        if u.path == "/demo":
            # pagina di prova con una scacchiera finta: serve a testare
            # l'overlay senza chess.com (stessa origine del server)
            fen = (q.get("fen") or ["rn1qkbnr/ppp2p1p/3p2p1/4p3/2B1P1b1/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 5"])[0]
            me = (q.get("me") or ["white"])[0]
            plies = [p for p in (q.get("plies") or [""])[0].split(",") if p]
            flip = (q.get("flip") or ["0"])[0] in ("1", "true")
            bare = (q.get("bare") or ["0"])[0] in ("1", "true")
            page = (
                DEMO_PAGE
                .replace("__ME__", "cc-user-block" if bare
                         else "cc-user-block-" + ("white" if me == "white" else "black"))
                .replace("__PLIES__", "".join(f'<li class="node">{p}</li>' for p in plies))
                .replace("__FEN__", fen)
            )
            page = page.replace("__GAMEFAKE__",
                                "document.getElementById('board-demo').game="
                                "{getOptions:()=>({flipped:true})};" if flip else "")
            if flip:
                # board ruotata: il rank in BASSO e' 8 (si gioca col nero in basso)
                page = page.replace(
                    '<text x="0.2" y="0.8" font-size="0.6">8</text>'
                    '<text x="0.2" y="7.8" font-size="0.6">1</text>',
                    '<text x="0.2" y="0.8" font-size="0.6">1</text>'
                    '<text x="0.2" y="7.8" font-size="0.6">8</text>',
                )
            body = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._cors()
            self._write(body)
            return
        if u.path == "/analyze":
            fen = (q.get("fen") or [""])[0]
            multipv = int((q.get("multipv") or ["6"])[0])
            t = float((q.get("time") or ["1.5"])[0])
            tol = int((q.get("tolerance") or ["90"])[0])
            return self._analyze({"fen": fen, "multipv": multipv, "time": t, "tolerance": tol})
        if u.path == "/predict":
            fen = (q.get("fen") or [""])[0]
            elo = int((q.get("elo") or ["1200"])[0])
            if not fen:
                return self._json(400, {"error": "fen mancante"})
            if ENGINE is None:
                return self._json(503, {"error": "motore non pronto"})
            return self._json(200, ENGINE.predict(fen, elo=elo))
        self._json(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except Exception:
            return self._json(400, {"error": "json non valido"})
        if u.path == "/analyze":
            return self._analyze(data)
        if u.path == "/predict":
            if ENGINE is None:
                return self._json(503, {"error": "motore non pronto"})
            fen = (data.get("fen") or "").strip()
            if not fen:
                return self._json(400, {"error": "fen mancante"})
            try:
                return self._json(200, ENGINE.predict(
                    fen,
                    elo=int(data.get("elo") or 1200),
                    time_s=float(data.get("time") or 0.3),
                    multipv=int(data.get("multipv") or 3),
                ))
            except Exception as e:
                traceback.print_exc()
                return self._json(500, {"error": str(e)})
        self._json(404, {"error": "not found"})

    def _analyze(self, data: dict):
        global REQ_COUNT
        if ENGINE is None:
            return self._json(503, {"error": "motore non pronto"})
        fen = (data.get("fen") or "").strip()
        moves = data.get("moves") or []
        if not fen and moves:
            # la scacchiera puo' essere disegnata su canvas (nessun pezzo nel DOM):
            # in quel caso il client manda la lista delle mosse e la posizione si
            # ricostruisce qui con python-chess
            try:
                fen = _fen_from_moves(moves, data.get("start_fen"))
            except Exception as e:
                return self._json(400, {"error": f"mosse non valide: {e}"})
        if not fen:
            return self._json(400, {"error": "fen mancante"})
        try:
            with COUNT_LOCK:
                REQ_COUNT += 1
            res = ENGINE.analyze(
                fen,
                multipv=int(data.get("multipv") or 6),
                time_s=float(data.get("time") or 1.5),
                depth=data.get("depth"),
                tolerance=int(data.get("tolerance") or 90),
                rating=int(data.get("rating") or 1200),
                mode=str(data.get("mode") or "spettacolo"),
                shallow_depth=int(data.get("shallow_depth") or 5),
                maia=bool(data.get("maia", False)),
                human_min_pct=float(data.get("human_min_pct") or 1.0),
                maia_elo_oppo=data.get("maia_elo_oppo"),
                my_color=data.get("my_color"),
                traps=bool(data.get("traps", True)),
                trap_time=float(data.get("trap_time") or 0.08),
                gambit_tolerance=int(data.get("gambit_tolerance") or 250),
            )
            return self._json(200, res)
        except ValueError as e:
            return self._json(400, {"error": f"posizione non valida: {e}"})
        except Exception as e:
            traceback.print_exc()
            return self._json(500, {"error": str(e)})


def _fen_from_moves(moves, start_fen=None):
    """Ricostruisce il FEN dalla lista delle mosse SAN (chess.com le mostra
    nella lista anche quando la scacchiera e' un canvas)."""
    import re as _re
    import chess

    board = chess.Board(start_fen) if start_fen else chess.Board()
    for raw in moves:
        san = str(raw).strip()
        san = _re.sub(r"^\d+\.+", "", san)      # "12.e4" -> "e4"
        san = _re.sub(r"[!?]+$", "", san)       # "Nxe5!!" -> "Nxe5"
        if not san:
            continue
        board.push(board.parse_san(san))
    return board.fen()


def main():
    global ENGINE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8188)
    ap.add_argument("--host", default="127.0.0.1",
                    help="0.0.0.0 per accettare il telefono in rete (meglio solo su Tailscale)")
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--hash", type=int, default=256)
    ap.add_argument("--engine", default=None)
    ap.add_argument("--no-maia", action="store_true", help="non caricare Maia-2")
    ap.add_argument("--engine-kind", default="stockfish", choices=["stockfish", "lc0"])
    ap.add_argument("--lc0-weights", default=None, help="percorso della rete .pb.gz")
    ap.add_argument("--lc0-backend", default="cuda-fp16",
                    help="backend lc0: cuda-fp16, cudnn-fp16, onnx-dml, blas...")
    ap.add_argument("--lc0-nodes", type=int, default=0, help="nodi per mossa (0 = usa il tempo)")
    ap.add_argument("--maia-model", default="rapid", choices=["rapid", "blitz"])
    args = ap.parse_args()

    sys.stdout.write("[tal] avvio Stockfish...\n")
    sys.stdout.flush()
    engine_path = args.engine
    lc0_args = None
    if args.engine_kind == "lc0":
        engine_path = engine_path or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "engine", "lc0-cuda12", "lc0.exe"
        )
        weights = args.lc0_weights or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "engine", "nets", "t1-256x10.pb.gz"
        )
        lc0_args = [
            f"--weights={os.path.abspath(weights)}",
            f"--backend={args.lc0_backend}",
            "--minibatch-size=1",
            "--nncache=200000",
            "--verbose-move-stats=false",
        ]
        if args.lc0_nodes:
            lc0_args.append(f"--nodes={args.lc0_nodes}")
    ENGINE = TalEngine(
        engine_path,
        threads=args.threads,
        hash_mb=args.hash,
        maia=not args.no_maia,
        maia_model=args.maia_model,
        kind=args.engine_kind,
        lc0_args=lc0_args,
    )
    ThreadingHTTPServer.allow_reuse_address = False  # su Windows evita due listener sulla stessa porta
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    sys.stdout.write(f"[tal] pronto su http://127.0.0.1:{args.port}/health\n")
    sys.stdout.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ENGINE.quit()


if __name__ == "__main__":
    main()
