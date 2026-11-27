"""Test end-to-end + prova visiva dell'estensione Tal Overlay.

Chrome branded >=137 ignora --load-extension: si carica l'estensione con il
comando CDP Extensions.loadUnpacked (serve --enable-unsafe-extension-debugging).
Lo script chiude banner cookie e modale "Start", avvia una partita contro il bot,
lancia l'analisi e salva due screenshot (prima/dopo).
"""
import base64
import json
import subprocess
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
EXT = r"C:\Users\boh\chess-tal\ext"
TARGET_URL = "https://www.chess.com/play/computer"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof2"
PORT = 9227
OUT = r"C:\Users\boh\chess-tal\tests"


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
        r = self.call(
            "Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True
        )
        if "exceptionDetails" in r:
            return {"__error": r["exceptionDetails"].get("text")}
        return r.get("result", {}).get("value")

    def shot(self, path):
        d = self.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            with open(path, "wb") as f:
                f.write(base64.b64decode(d["data"]))
            return path
        return None


PANEL_JS = """(() => {
  const h = document.getElementById('tal-overlay-host');
  if (!h) return {overlay:false};
  const s = h.shadowRoot;
  return {
    overlay: true,
    stat: s.querySelector('#stat').textContent,
    err: (s.querySelector('.err')||{}).textContent || null,
    rawErr: window.__talLastError || null,
    turn: s.querySelector('#turn').innerText,
    rows: [...s.querySelectorAll('.row')].map(r => r.innerText.replace(/\\n/g,' | ')),
    arrows: s.querySelectorAll('#arrows g').length,
    arrowPts: [...s.querySelectorAll('#arrows line')].slice(0,3).map(l =>
      `${l.getAttribute('x1')},${l.getAttribute('y1')} -> ${l.getAttribute('x2')},${l.getAttribute('y2')}`),
    boardRect: (() => { const b=document.querySelector('wc-chess-board');
      if(!b) return null; const r=b.getBoundingClientRect();
      return [Math.round(r.x),Math.round(r.y),Math.round(r.width),Math.round(r.height)]; })()
  };
})()"""


def main():
    proc = subprocess.Popen(
        [
            CHROME,
            "--headless=new",
            f"--remote-debugging-port={PORT}",
            "--remote-debugging-address=127.0.0.1",
            f"--user-data-dir={PROFILE}",
            "--enable-unsafe-extension-debugging",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-size=1500,1000",
            "about:blank",
        ],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        ver = None
        for _ in range(40):
            try:
                ver = json.load(
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=3)
                )
                break
            except Exception:
                time.sleep(1)
        print("Chrome:", ver.get("Browser"))

        b = WS(ver["webSocketDebuggerUrl"])
        print("estensione:", b.call("Extensions.loadUnpacked", path=EXT).get("id"))

        tid = b.call("Target.createTarget", url=TARGET_URL)["targetId"]
        time.sleep(2)
        page = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        page.call("Runtime.enable")
        page.call("Page.enable")
        page.call("Emulation.setDeviceMetricsOverride",
                  width=1500, height=1000, deviceScaleFactor=1, mobile=False)

        for _ in range(40):
            if page.js("document.querySelectorAll('.piece').length") >= 32:
                break
            time.sleep(1)

        # banner cookie + modale "Start"
        page.js("""(() => {
          const click = (re) => { const b=[...document.querySelectorAll('button')]
            .find(x => re.test(x.textContent||'')); if (b) { b.click(); return b.textContent.trim(); } return null; };
          return [click(/^(i accept|accetta)/i), click(/reject all|rifiuta/i)];
        })()""")
        time.sleep(2)
        clicked = page.js("""(() => {
          const b=[...document.querySelectorAll('button')].find(x => /^(start|inizia|play)$/i.test((x.textContent||'').trim()));
          if (b) { b.click(); return b.textContent.trim(); } return null; })()""")
        print("bottone avviato:", clicked)
        time.sleep(5)

        print("pezzi:", page.js("document.querySelectorAll('.piece').length"))
        print("DIAG:", json.dumps(page.js("""(() => ({
          clocks: [...document.querySelectorAll('[class*="clock"]')].map(e=>e.className).slice(0,8),
          turnCls: [...document.querySelectorAll('.clock-player-turn')].map(e =>
             (e.closest('#board-layout-player-top, #board-layout-player-bottom')||{}).id || e.className),
          bottomUser: (document.querySelector('#board-layout-player-bottom [class*="user-block-"]')||{}).className||null,
          topUser: (document.querySelector('#board-layout-player-top [class*="user-block-"]')||{}).className||null,
          nodes: document.querySelectorAll('.node').length
        }))()"""), ensure_ascii=False))

        page.js("""(() => { const s=document.getElementById('tal-overlay-host').shadowRoot;
            const b=s.getElementById('solo'); if(b && !b.classList.contains('on')) b.click(); })()""")
        page.shot(OUT + r"\shot_before.png")
        page.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'a',altKey:true,bubbles:true}))")

        panel = None
        for _ in range(30):
            time.sleep(1)
            panel = page.js(PANEL_JS)
            if panel.get("rows"):
                break
        print("PANNELLO:", json.dumps(panel, indent=2, ensure_ascii=False))
        print("screenshot:", page.shot(OUT + r"\shot_after.png"))
    finally:
        proc.terminate()
        time.sleep(2)


if __name__ == "__main__":
    main()
