"""Due difetti visti in partita vera:

A. board ruotata (giochi nero) e nessuna classe utile -> il colore deve venire
   dalla GEOMETRIA delle coordinate, non dall'ordine del DOM;
B. se il MutationObserver non scatta (board rimontata, DOM muto) il pannello
   deve comunque ripartire: lo fa il watchdog indipendente.
"""
import base64
import json
import subprocess
import sys
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_wd"
PORT = 9236
BASE = "http://127.0.0.1:8188"
SRC = r"C:\Users\boh\chess-tal\ext\content.js"

# bianco muove, 4 semimosse — stessa posizione nei due casi
FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3"
# dopo 3.Bc4 il nero muove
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


SNAP = """(() => {
  const h = document.getElementById('tal-overlay-host');
  if (!h) return {overlay: false};
  const s = h.shadowRoot;
  return {
    io: (s.querySelector('#mycol') || {}).textContent || null,
    head: (s.querySelector('.list .hint') || {}).textContent || null,
    rows: [...s.querySelectorAll('.row')].map(r => r.innerText.replace(/\\n/g, ' | ')),
    stat: s.querySelector('#stat').textContent,
    body: window.__talLastBody || null,
    data: window.__talLastData || null,
    warn: (s.querySelector('.warn') || {}).textContent || null,
    dbg: (typeof window.__talDebug === 'function') ? window.__talDebug() : null,
  };
})()"""

# sposta l'alfiere f1 -> c4 e aggiunge il nodo 5 come fa chess.com
MOVE = """(() => {
  const b = document.getElementById('board-demo');
  const a = b.querySelector('.piece.wb.square-61');
  if (!a) return 'no alfiere';
  a.classList.remove('square-61'); a.classList.add('square-34');
  a.style.left = '25%'; a.style.top = '37.5%';
  const ul = document.querySelector('.vertical-move-list');
  const li = document.createElement('li'); li.className = 'node'; li.textContent = 'Bc4';
  ul.appendChild(li);
  return 'Bc4';
})()"""


def open_page(b, query, body, stub_observer=False):
    tid = b.call("Target.createTarget", url=BASE + query)["targetId"]
    time.sleep(2.5)
    p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
    p.call("Runtime.enable")
    p.call("Page.enable")
    p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
           deviceScaleFactor=1, mobile=False)
    p.js(f"try{{localStorage.clear(); localStorage.setItem('tal:srv','{BASE}')}}catch(e){{}}")
    if stub_observer:
        # l'observer non deve piu' scattare: resta solo il watchdog
        p.js("window.__talRealMO = MutationObserver;"
             "window.MutationObserver = class { constructor(){} observe(){} disconnect(){} };")
    p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)
    return p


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

        # ---------------- A: board ruotata, nessuna classe colore
        q = (f"/demo?fen={FEN.replace(' ', '%20')}&bare=1&flip=1&plies=e4,e5,Nf3,Nc6")
        p = open_page(b, q, body)
        for _ in range(40):
            time.sleep(0.2)
            s = p.js(SNAP)
            if s.get("body"):
                break
        print("\nA) board ruotata, senza classi:", json.dumps(
            {"io": s.get("io"), "my_color": (s.get("body") or {}).get("my_color"),
             "warn": s.get("warn"), "dbg": s.get("dbg")}, ensure_ascii=False))
        if (s.get("body") or {}).get("my_color") != "black":
            ok = False
            print("FALLITO A: colore dedotto", (s.get("body") or {}).get("my_color"), "atteso black")
        if "N" not in (s.get("io") or ""):
            ok = False
            print("FALLITO A: l'etichetta dice", s.get("io"))
        if (s.get("dbg") or {}).get("flipped") is not True:
            ok = False
            print("FALLITO A: flip non riconosciuto ->", (s.get("dbg") or {}).get("flipped"))

        # ---------------- B: senza MutationObserver, solo watchdog
        q = (f"/demo?fen={FEN.replace(' ', '%20')}&me=black&plies=e4,e5,Nf3,Nc6")
        p = open_page(b, q, body, stub_observer=True)
        for _ in range(60):
            time.sleep(0.2)
            s = p.js(SNAP)
            if s.get("rows") and "veloce" not in (s.get("stat") or ""):
                break
        print("\nB) prima mossa:", (s.get("body") or {}).get("fen", "")[:40], "|", s.get("stat"))
        before = (s.get("body") or {}).get("fen")
        print("   mossa + nodo:", p.js(MOVE))
        got = None
        for _ in range(40):          # max 8 s, il watchdog batte ogni 800 ms
            time.sleep(0.25)
            s2 = p.js(SNAP)
            # il watchdog ha rilanciato E la risposta e' arrivata
            if ((s2.get("body") or {}).get("fen") != before and s2.get("rows")
                    and "veloce" not in (s2.get("stat") or "")):
                got = s2
                break
        if not got:
            ok = False
            print("FALLITO B: il pannello non si e' ripreso senza observer")
        else:
            print("   ripreso:", (got.get("body") or {}).get("fen", "")[:40], "|", got.get("stat"))
            if got["body"]["fen"].split(" ")[0] != FEN_B.split(" ")[0]:
                ok = False
                print("FALLITO B: posizione sbagliata")

        d = p.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            out = r"C:\Users\boh\chess-tal\tests\watchdog_proof.png"
            open(out, "wb").write(base64.b64decode(d["data"]))
            print("screenshot:", out)
    finally:
        proc.terminate()
        time.sleep(2)
    print("ESITO:", "OK" if ok else "FALLITO")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
