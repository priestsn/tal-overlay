"""Verifica il FILE userscript (userscript/tal-overlay.user.js) su una scacchiera
di prova servita dallo stesso server: stessa origine, quindi il percorso fetch
funziona; GM_xmlhttpRequest resta l'unica parte che richiede Tampermonkey."""
import base64
import json
import subprocess
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_us"
PORT = 9232
OUT = r"C:\Users\boh\chess-tal\tests\userscript_shot.png"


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


def main():
    src = open(r"C:\Users\boh\chess-tal\userscript\tal-overlay.user.js", encoding="utf-8").read()
    # togliamo solo il blocco // ==UserScript== (non e' JS eseguibile a mano)
    body = src.split("// ==/UserScript==", 1)[1]

    proc = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         "--remote-debugging-address=127.0.0.1", f"--user-data-dir={PROFILE}",
         "--no-first-run", "--no-default-browser-check", "--window-size=1500,1000", "about:blank"],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        ver = None
        for _ in range(40):
            try:
                ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=3))
                break
            except Exception:
                time.sleep(0.1)
        b = WS(ver["webSocketDebuggerUrl"])
        tid = b.call("Target.createTarget", url="http://192.168.1.50:8188/demo?fen=r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R%20w%20KQkq%20-%200%203")["targetId"]
        time.sleep(3)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        p.call("Page.enable")
        p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)
        p.js("try{localStorage.clear(); localStorage.setItem('tal:srv','http://192.168.1.50:8188')}catch(e){}")
        print("  (test come farebbe il telefono: pagina e server visti dalla LAN)")
        print("pezzi nella pagina demo:", p.js("document.querySelectorAll('.piece').length"))
        print("GM_xmlhttpRequest disponibile:", p.js("typeof GM_xmlhttpRequest"))

        r = p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)
        print("script iniettato, eccezioni:", "exceptionDetails" in r)
        print("overlay:", p.js("!!document.getElementById('tal-overlay-host')"))

        print("attendo l'analisi AUTOMATICA (nessun Alt+A premuto)...")
        import time as _t
        t0 = _t.time()
        first = None
        panel = None
        for _ in range(25):
            time.sleep(0.1)
            panel = p.js("""(() => {
              const h = document.getElementById('tal-overlay-host');
              if (!h) return {overlay:false};
              const s = h.shadowRoot;
              return {stat:s.querySelector('#stat').textContent,
                      err:(s.querySelector('.err')||{}).textContent||null,
                      rawErr:window.__talLastError||null,
                      rows:[...s.querySelectorAll('.row')].map(r=>r.innerText.replace(/\\n/g,' | ')),
                      arrows:s.querySelectorAll('#arrows g').length};
            })()""")
            if panel.get("rows") and first is None:
                first = _t.time() - t0
                print(f"  prima risposta a {first*1000:.0f} ms: {panel.get('stat')} {panel['rows'][:1]}")
            if panel.get("rows") and "veloce" not in (panel.get("stat") or ""):
                print(f"  approfondita a {(_t.time()-t0)*1000:.0f} ms: {panel.get('stat')}")
                break
        print("PANNELLO:", json.dumps(panel, indent=2, ensure_ascii=False))

        # --- misura mossa -> frecce: cambio la scacchiera e cronometro l'aggiornamento
        import time as _t
        stat_before = p.js("document.getElementById('tal-overlay-host').shadowRoot.querySelector('#stat').textContent")
        t1 = _t.time()
        p.js("""(() => {
          // mossa legale: cavallo b1 -> c3 (c3 e' vuota in questo FEN)
          const b = document.getElementById('board-demo');
          const cav = b.querySelector('.piece.wn.square-21');
          if (!cav) return 'no cavallo';
          cav.classList.remove("square-21");
          cav.classList.add("square-33");
          cav.style.left = '25%'; cav.style.top = '62.5%';
          return 'mosso';
        })()""")
        fen_before = p.js("""(() => { const ps=[...document.querySelectorAll('.piece')].map(e=>e.className.match(/square-(\d)(\d)/).slice(1).join('')+e.className.match(/\s([wb][pnbrqk])\s/)[1]); return ps.sort().join(',').slice(0,60); })()""")
        print("  pezzi prima:", fen_before)
        time.sleep(0.4)
        fen_after = p.js("""(() => { const ps=[...document.querySelectorAll('.piece')].map(e=>e.className.match(/square-(\d)(\d)/).slice(1).join('')+e.className.match(/\s([wb][pnbrqk])\s/)[1]); return ps.sort().join(',').slice(0,60); })()""")
        print("  pezzi dopo: ", fen_after)
        time.sleep(1.5)   # lascia finire i due passaggi, senza inquinare il thread
        t = p.js("JSON.stringify(window.__talT || {})")
        print("  tempi interni (ms):", t)
        d = p.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            open(OUT, "wb").write(base64.b64decode(d["data"]))
            print("screenshot:", OUT)
    finally:
        proc.terminate()
        time.sleep(2)


if __name__ == "__main__":
    main()
