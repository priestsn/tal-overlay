"""Stress: due mosse ravvicinate, la seconda MENTRE l'analisi della prima e' in corso.

Riproduce quello che succede in partita quando muovi veloce (o l'avversario
risponde subito): l'analisi precedente e' ancora in volo.

Misura:
 1. il pannello non deve MAI mostrare le mosse della posizione precedente
    ("mosse vecchie") quando la board e' gia' cambiata;
 2. l'ultima analisi deve essere quella dell'ultima posizione, non della prima;
 3. quante richieste partono (se il poll rilancia, il server si intasa).
"""
import base64
import json
import subprocess
import sys
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_race"
PORT = 9235
BASE = "http://127.0.0.1:8188"
SRC = r"C:\Users\boh\chess-tal\ext\content.js"

FEN_A = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3"
FEN_B = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 3"
FEN_C = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4"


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


MOVE_B = """(() => {
  const b = document.getElementById('board-demo');
  const alfiere = b.querySelector('.piece.wb.square-61');
  if (!alfiere) return 'alfiere f1 non trovato';
  alfiere.classList.remove('square-61');
  alfiere.classList.add('square-34');
  alfiere.style.left = '25%'; alfiere.style.top = '37.5%';
  const ul = document.querySelector('.vertical-move-list');
  const li = document.createElement('li'); li.className = 'node'; li.textContent = 'Bc4';
  ul.appendChild(li);
  return 'B applicata';
})()"""

MOVE_C = """(() => {
  const b = document.getElementById('board-demo');
  const cav = b.querySelector('.piece.bn.square-78');
  if (!cav) return 'cavallo g8 non trovato';
  cav.classList.remove('square-78');
  cav.classList.add('square-66');
  cav.style.left = '62.5%'; cav.style.top = '25%';
  const ul = document.querySelector('.vertical-move-list');
  const li = document.createElement('li'); li.className = 'node'; li.textContent = 'Nf6';
  ul.appendChild(li);
  return 'C applicata';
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
    head: (s.querySelector('.list .hint') || {}).textContent || null,
    plies: document.querySelectorAll('.vertical-move-list .node').length,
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
        tid = b.call("Target.createTarget",
                     url=f"{BASE}/demo?fen={FEN_A.replace(' ', '%20')}&me=white&plies=e4,e5,Nf3,Nc6")["targetId"]
        time.sleep(2.5)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        p.call("Page.enable")
        p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)
        p.js(f"try{{localStorage.clear(); localStorage.setItem('tal:srv','{BASE}')}}catch(e){{}}")
        p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)

        for _ in range(50):
            time.sleep(0.2)
            s0 = p.js(SNAP)
            if s0.get("rows") and "veloce" not in (s0.get("stat") or ""):
                break
        print("A (bianco, 4 semimosse):", json.dumps(s0, ensure_ascii=False)[:220])

        req_before = requests_count()
        print("mossa B:", p.js(MOVE_B))
        time.sleep(0.20)                 # siamo DENTRO l'analisi della B
        mid1 = p.js(SNAP)
        print("200 ms dopo B:", json.dumps(mid1, ensure_ascii=False)[:220])

        print("mossa C (mentre B e' in analisi):", p.js(MOVE_C))
        time.sleep(0.15)
        mid2 = p.js(SNAP)
        print("dopo C:", json.dumps(mid2, ensure_ascii=False)[:220])

        for _ in range(40):              # aspetto che si assesti (max 8 s)
            time.sleep(0.2)
            end = p.js(SNAP)
            if end.get("bodyFen") == FEN_C and "veloce" not in (end.get("stat") or ""):
                break
        req_after = requests_count()
        print("finale:", json.dumps(end, ensure_ascii=False)[:300])
        print(f"richieste totali per 2 mosse: {req_after - req_before}")

        d = p.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            out = r"C:\Users\boh\chess-tal\tests\stale_final.png"
            open(out, "wb").write(base64.b64decode(d["data"]))
            print("screenshot:", out)

        # 1. mai righe di un'altra posizione: dopo C il pannello o e' vuoto
        #    ("analisi…") o mostra le mie mosse, MAI la previsione della posizione B
        if mid2.get("rows") and (mid2.get("head") or "").startswith("LUI GIOCA"):
            ok = False
            print("FALLITO dopo C: mostra ancora la previsione della posizione precedente "
                  f"(head={mid2.get('head')!r})")
        if mid2.get("rows") and mid2.get("phase") == "opponent":
            ok = False
            print("FALLITO dopo C: fase avversario su una posizione che e' mia")
        # 2. l'ultima analisi deve essere della posizione C (prime 4 parti del FEN)
        key = lambda f: " ".join((f or "").split(" ")[:4])
        if key(end.get("bodyFen")) != key(FEN_C):
            ok = False
            print("FALLITO: ultima analisi =", end.get("bodyFen"), "attesa", FEN_C)
        # 3. niente martellamento
        if req_after - req_before > 8:
            ok = False
            print("FALLITO: troppe richieste per 2 mosse:", req_after - req_before)
    finally:
        proc.terminate()
        time.sleep(2)
    print("ESITO:", "OK" if ok else "FALLITO")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
