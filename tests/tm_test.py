"""Test Tampermonkey in due fasi: (1) installa l'estensione, (2) riavvia il
browser (le regole DNR di TM si registrano all'avvio), (3) installa l'userscript
dall'URL locale, (4) verifica l'overlay su chess.com."""
import base64
import json
import subprocess
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
TM_PATH = r"C:\Users\boh\AppData\Local\Temp\tm\tampermonkey"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_tm2"
PORT = 9231
US_URL = "http://127.0.0.1:8188/tal-overlay.user.js"
OUT = r"C:\Users\boh\chess-tal\tests\tm_shot.png"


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


def launch():
    return subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         "--remote-debugging-address=127.0.0.1", f"--user-data-dir={PROFILE}",
         "--enable-unsafe-extension-debugging", "--no-first-run",
         "--no-default-browser-check", "--window-size=1500,1000", "about:blank"],
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )


def browser_ws():
    for _ in range(40):
        try:
            ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=3))
            return WS(ver["webSocketDebuggerUrl"])
        except Exception:
            time.sleep(1)
    raise RuntimeError("Chrome non risponde su CDP")


DEEP = """
window.__deepAll = (root, out = []) => {
  for (const el of root.querySelectorAll('*')) {
    out.push(el);
    if (el.shadowRoot) window.__deepAll(el.shadowRoot, out);
  }
  return out;
};
window.__texts = () => window.__deepAll(document)
  .map(e => (e.innerText || '').trim()).filter(Boolean).slice(0, 25);
window.__clickText = (re) => {
  const els = window.__deepAll(document).filter(e => {
    const t = (e.innerText || e.textContent || '').trim();
    return t && re.test(t) && t.length < 60 && ['BUTTON', 'A', 'DIV', 'SPAN'].includes(e.tagName);
  });
  if (!els.length) return null;
  els[0].click();
  return els[0].tagName + ':' + (els[0].innerText || els[0].textContent || '').trim();
};
"""


def main():
    p1 = launch()
    try:
        b = browser_ws()
        print("TM id:", b.call("Extensions.loadUnpacked", path=TM_PATH).get("id"))
    finally:
        p1.terminate()
        time.sleep(4)

    p2 = launch()
    try:
        b = browser_ws()
        tid = b.call("Target.createTarget", url=US_URL)["targetId"]
        time.sleep(6)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        print("url:", p.js("location.href"))
        print("titolo:", p.js("document.title"))
        p.js(DEEP)
        print("testi:", json.dumps(p.js("window.__texts()"), ensure_ascii=False)[:400])
        print("click install:", p.js("window.__clickText(/^(installa|install)/i)"))
        time.sleep(5)
        print("url dopo:", p.js("location.href"))

        tid2 = b.call("Target.createTarget", url="https://www.chess.com/play/computer")["targetId"]
        time.sleep(3)
        q = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid2}")
        q.call("Runtime.enable")
        q.call("Page.enable")
        q.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)
        for _ in range(40):
            if q.js("document.querySelectorAll('.piece').length") >= 32:
                break
            time.sleep(1)
        print("pezzi:", q.js("document.querySelectorAll('.piece').length"))
        print("overlay:", q.js("!!document.getElementById('tal-overlay-host')"))
        q.js("document.dispatchEvent(new KeyboardEvent('keydown',{key:'a',altKey:true,bubbles:true}))")
        panel = None
        for _ in range(25):
            time.sleep(1)
            panel = q.js("""(() => {
              const h = document.getElementById('tal-overlay-host');
              if (!h) return {overlay:false};
              const s = h.shadowRoot;
              return {stat:s.querySelector('#stat').textContent,
                      err:(s.querySelector('.err')||{}).textContent||null,
                      rawErr:window.__talLastError||null,
                      rows:[...s.querySelectorAll('.row')].map(r=>r.innerText.replace(/\\n/g,' | ')),
                      arrows:s.querySelectorAll('#arrows g').length};
            })()""")
            if panel.get("rows"):
                break
        print("PANNELLO:", json.dumps(panel, indent=2, ensure_ascii=False))
        d = q.call("Page.captureScreenshot", format="png")
        if d.get("data"):
            open(OUT, "wb").write(base64.b64decode(d["data"]))
            print("screenshot:", OUT)
    finally:
        p2.terminate()
        time.sleep(2)


if __name__ == "__main__":
    main()
