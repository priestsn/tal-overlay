"""Prova visiva su una posizione Tattica (Légal): riscrive i pezzi nel DOM della
scacchiera chess.com con il FEN dato, lancia l'analisi e salva lo screenshot."""
import base64
import json
import subprocess
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXT = r"C:\Users\boh\chess-tal\ext"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof3"
PORT = 9228
OUT = r"C:\Users\boh\chess-tal\tests\demo_tactic.png"
FEN = "rn1qkbnr/ppp2p1p/3p2p1/4p3/2B1P1b1/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 5"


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
            return {"__error": r["exceptionDetails"].get("text")}
        return r.get("result", {}).get("value")


def main():
    proc = subprocess.Popen(
        [
            CHROME, "--headless=new",
            f"--remote-debugging-port={PORT}", "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={PROFILE}", "--enable-unsafe-extension-debugging",
            "--no-first-run", "--no-default-browser-check", "--window-size=1500,1000",
            "about:blank",
        ],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        ver = None
        for _ in range(40):
            try:
                ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=3))
                break
            except Exception:
                time.sleep(1)
        b = WS(ver["webSocketDebuggerUrl"])
        b.call("Extensions.loadUnpacked", path=EXT)
        tid = b.call("Target.createTarget", url="https://www.chess.com/play/computer")["targetId"]
        time.sleep(2)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        p.call("Page.enable")
        p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)
        for _ in range(40):
            if p.js("document.querySelectorAll('.piece').length") >= 32:
                break
            time.sleep(1)
        p.js("""(() => { const c=[...document.querySelectorAll('button')]
            .filter(b=>/i accept|accetta tutto/i.test(b.textContent||'')); c.forEach(b=>b.click()); })()""")
        time.sleep(2)

        # riscrive la scacchiera con il FEN della posizione tattica
        res = p.js("""(() => {
          const FEN = __FEN__;
          const board = document.querySelector('wc-chess-board');
          if (!board) return 'no board';
          const grid = {};
          const rows = FEN.split(' ')[0].split('/');
          rows.forEach((row, i) => {
            let f = 1;
            for (const ch of row) {
              if (/[1-8]/.test(ch)) { f += parseInt(ch, 10); continue; }
              grid[f + ',' + (8 - i)] = ch;
              f++;
            }
          });
          board.querySelectorAll('.piece').forEach(e => e.remove());
          let n = 0;
          for (const k in grid) {
            const [f, r] = k.split(',').map(Number);
            const ch = grid[k];
            const color = ch === ch.toUpperCase() ? 'w' : 'b';
            const d = document.createElement('div');
            d.className = `piece ${color}${ch.toLowerCase()} square-${f}${r}`;
            d.style.cssText = 'position:absolute;width:12.5%;height:12.5%;' +
              `left:${(f-1)*12.5}%;top:${(8-r)*12.5}%;pointer-events:none;`;
            board.appendChild(d);
            n++;
          }
          return 'pezzi scritti: ' + n;
        })()""".replace("__FEN__", json.dumps(FEN)))
        print(res)
        time.sleep(1)
        # attiva "Solo !!" e lancia l'analisi
        p.js("""(() => {
          const s = document.getElementById('tal-overlay-host').shadowRoot;
          const b = s.getElementById('solo');
          if (b && !b.classList.contains('on')) b.click();
          const m = s.getElementById('maia');
          if (m && !m.classList.contains('on')) m.click();
          return [b.className, m.className];
        })()""")
        p.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'a',altKey:true,bubbles:true}))")
        out = None
        for _ in range(30):
            time.sleep(1)
            out = p.js("""(() => {
              const h = document.getElementById('tal-overlay-host');
              if (!h) return null; const s = h.shadowRoot;
              return {stat:s.querySelector('#stat').textContent,
                      rows:[...s.querySelectorAll('.row')].map(r=>r.innerText.replace(/\\n/g,' | ')),
                      arrows:s.querySelectorAll('#arrows g').length,
                      pts:[...s.querySelectorAll('#arrows line')].map(l=>[+l.getAttribute('x1'),+l.getAttribute('y1'),+l.getAttribute('x2'),+l.getAttribute('y2')]),
                      rect:(()=>{const r=document.querySelector('wc-chess-board').getBoundingClientRect();return [r.x,r.y,r.width,r.height];})()}; })()""")
            if out and out.get("rows"):
                break
        print(json.dumps(out, indent=2, ensure_ascii=False))
        d = p.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            open(OUT, "wb").write(base64.b64decode(d["data"]))
            print("screenshot:", OUT)
    finally:
        proc.terminate()
        time.sleep(2)


if __name__ == "__main__":
    main()
