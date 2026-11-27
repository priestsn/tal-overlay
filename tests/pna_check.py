"""Verifica se dal CONTESTO PAGINA di chess.com si puo' chiamare il server locale
(serve per capire se un userscript senza GM_xmlhttpRequest puo' funzionare)."""
import json
import subprocess
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_pna"
PORT = 9229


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
            return {"__error": str(r["exceptionDetails"].get("text")),
                    "detail": str(r["exceptionDetails"].get("exception", {}).get("description"))[:300]}
        return r.get("result", {}).get("value")


def main():
    proc = subprocess.Popen(
        [CHROME, "--headless=new", f"--remote-debugging-port={PORT}",
         "--remote-debugging-address=127.0.0.1", f"--user-data-dir={PROFILE}",
         "--no-first-run", "--no-default-browser-check", "about:blank"],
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
        tid = b.call("Target.createTarget", url="https://www.chess.com/play/computer")["targetId"]
        time.sleep(2)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        for _ in range(30):
            if p.js("document.querySelectorAll('.piece').length") >= 32:
                break
            time.sleep(1)
        print("pagina:", p.js("location.href"))
        print("fetch dal contesto pagina ->", json.dumps(p.js(
            """fetch('http://127.0.0.1:8188/health')
                 .then(r => r.text().then(t => 'OK ' + r.status + ' ' + t))
                 .catch(e => 'ERR ' + e.message)"""
        ), ensure_ascii=False))
    finally:
        proc.terminate()
        time.sleep(2)


if __name__ == "__main__":
    main()
