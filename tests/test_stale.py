"""Stress: cambia la posizione mentre l'analisi e' in corso.

Misura due difetti:
 1. quante richieste partono per UNA sola mossa (se il poll rilancia, il server
    si intasa e il pannello sembra rotto);
 2. se il pannello, subito dopo il cambio, mostra ancora le mosse della
    posizione precedente (mosse vecchie).
"""
import base64
import json
import subprocess
import sys
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_st"
PORT = 9234
BASE = "http://127.0.0.1:8188"
SRC = r"C:\Users\boh\chess-tal\ext\content.js"

# dopo 1.e4 e5 2.Nf3 Nc6 (bianco muove) e la successiva 3.Bc4 (nero muove)
FEN_A = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3"
FEN_B = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 3"


class WS:
    def __init__(self, url):
        self.ws = websocket.create_connection(url, suppress_origin=True, timeout=120)
        self.id = 0

    def call(self, method, **params):
        self.id += 1
        self.ws.send(json.dumps({"id": self.id, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.id:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            return {"__error": str(r["exceptionDetails"].get("text"))}
        return r.get("result", {}).get("value")


def requests_count():
    d = json.load(urllib.request.urlopen(BASE + "/health", timeout=5))
    return d["requests"]


# sposta il cavallo c1->g5 e' illegale: uso un pezzo che in A sta su f1 (alfiere)
# e in B sta su c4, cioe' esattamente la mossa 3.Bc4 che sto simulando.
MOVE_B = """(() => {
  const b = document.getElementById('board-demo');
  const alfiere = b.querySelector('.piece.wb.square-61');   // f1
  if (!alfiere) return 'alfiere f1 non trovato';
  alfiere.classList.remove('square-61');
  alfiere.classList.add('square-34');                        // c4
  alfiere.style.left = '25%';
  alfiere.style.top = '37.5%';
  return 'mosso';
})()"""

SNAP = """(() => {
  const h = document.getElementById('tal-overlay-host');
  if (!h) return {overlay: false};
  const s = h.shadowRoot;
  return {
    rows: [...s.querySelectorAll('.row')].map(r => r.innerText.replace(/\\n/g, ' | ')),
    arrows: s.querySelectorAll('#arrows g').length,
    stat: s.querySelector('#stat').textContent,
    bodyFen: (window.__talLastBody || {}).fen || null,
    phase: (window.__talLastData || {}).phase || null,
  };
})()"""


def main():
    body = open(SRC, encoding="utf-8").read()
    proc = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         "--remote-debugging-address=127.0.0.1", f"--user-data-dir={PROFILE}",
         "--no-first-run", "--no-default-browser-check", "--window-size=1500,1000", "about:blank"],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    ok = True
    try:
        ver = None
        for _ in range(60):
            try:
                ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=3))
                break
            except Exception:
                time.sleep(0.1)
        b = WS(ver["webSocketDebuggerUrl"])
        tid = b.call("Target.createTarget", url=f"{BASE}/demo?fen={FEN_A.replace(' ', '%20')}"
                                          f"&me=white&plies=e4,e5,Nf3,Nc6")["targetId"]
        time.sleep(2.5)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        p.call("Page.enable")
        p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)
        p.js(f"try{{localStorage.clear(); localStorage.setItem('tal:srv','{BASE}')}}catch(e){{}}")
        p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)

        # 1. prima analisi completa
        for _ in range(40):
            time.sleep(0.2)
            s0 = p.js(SNAP)
            if s0.get("rows") and "veloce" not in (s0.get("stat") or ""):
                break
        print("posizione A:", json.dumps(s0, ensure_ascii=False)[:300])

        # 2. UNA mossa, poi misuro quante richieste parte il client per quella mossa
        req_before = requests_count()
        print("mossa simulata:", p.js(MOVE_B))
        time.sleep(0.12)                    # subito dopo: cosa mostra il pannello?
        mid = p.js(SNAP)
        print("dopo 120 ms :", json.dumps(mid, ensure_ascii=False)[:300])
        if mid.get("bodyFen") == FEN_A and mid.get("rows"):
            print("  -> MOSSE VECCHIE: mostra ancora la posizione A con la board su B")
        time.sleep(3.0)
        req_after = requests_count()
        end = p.js(SNAP)
        print("dopo 3 s    :", json.dumps(end, ensure_ascii=False)[:300])
        print(f"richieste per UNA mossa: {req_after - req_before}")
        d = p.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            out = r"C:\Users\boh\chess-tal\tests\stale_after_move.png"
            open(out, "wb").write(base64.b64decode(d["data"]))
            print("screenshot:", out)

        if req_after - req_before > 3:
            ok = False
            print("FALLITO: il client ha martellato il server per una sola mossa")
        if end.get("bodyFen") != FEN_B:
            ok = False
            print("FALLITO: l'ultima analisi non e' quella della posizione B")
        if mid.get("bodyFen") == FEN_A and mid.get("rows"):
            ok = False
            print("FALLITO: mosse vecchie visibili dopo il cambio di posizione")
    finally:
        proc.terminate()
        time.sleep(2)
    print("ESITO:", "OK" if ok else "FALLITO")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
