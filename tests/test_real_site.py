"""Prova SUL SITO VERO: la board espone game.getFEN()/getPlayingAs().

Non serve il server locale (il fetch verso 127.0.0.1 da https e' bloccato dal
browser): qui si verifica solo la LETTURA della posizione e del colore.
"""
import json
import subprocess
import sys
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_real"
PORT = 9238
URL = "https://www.chess.com/play/computer"
SRC = r"C:\Users\boh\chess-tal\ext\content.js"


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
        for _ in range(80):
            try:
                ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=3))
                break
            except Exception:
                time.sleep(0.1)
        b = WS(ver["webSocketDebuggerUrl"])
        tid = b.call("Target.createTarget", url=URL)["targetId"]
        time.sleep(9)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        p.call("Page.enable")
        p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)

        game = p.js("""(() => {const e=document.querySelector('wc-chess-board'); if(!e) return null;
          let fen=null, as=null;
          try { fen = e.game && e.game.getFEN ? e.game.getFEN() : null; } catch(x){}
          try { as = e.game && e.game.getPlayingAs ? e.game.getPlayingAs() : null; } catch(x){}
          let flip=null;
          try { flip = e.game && e.game.getOptions ? e.game.getOptions().flipped : null; } catch(x){}
          const coords = e.querySelectorAll('svg.coordinates text, [class*="coordinate"] text').length;
          return {fen, playingAs: as, hasGame: !!e.game, flipped: flip, coordTexts: coords};})()""")
        print("board.game sul sito:", game)
        if not game or not game.get("fen"):
            print("SITO NON DISPONIBILE per la prova (board o game assenti)")
            ok = False
        else:
            p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)
            time.sleep(2)
            dbg = p.js("(typeof window.__talDebug==='function') ? window.__talDebug() : null")
            body_sent = p.js("window.__talLastBody || null")
            print("__talDebug:", json.dumps(dbg, ensure_ascii=False))
            print("body inviato:", (json.dumps(body_sent, ensure_ascii=False)[:200]))
            if not dbg:
                ok = False
                print("FALLITO: lo script non espone __talDebug (non iniettato?)")
            else:
                if dbg.get("myColor") != ("white" if game["playingAs"] == 1 else "black"):
                    ok = False
                    print("FALLITO: myColor", dbg.get("myColor"), "atteso da getPlayingAs", game["playingAs"])
                # state.fen resta null se il server non risponde (qui il fetch e'
                # bloccato dal browser): la prova e' il FEN che lo script INVIA
                if dbg.get("fen") and not dbg["fen"].startswith("game:"):
                    ok = False
                    print("FALLITO: la chiave non usa il FEN del gioco:", dbg.get("fen"))
                if game.get("flipped") is not None and dbg.get("flipped") != game["flipped"]:
                    ok = False
                    print("FALLITO: flip letto", dbg.get("flipped"), "atteso", game["flipped"])
                if not body_sent or body_sent.get("fen") != game["fen"]:
                    ok = False
                    print("FALLITO: FEN inviato", body_sent.get("fen"), "atteso", game["fen"])
    finally:
        proc.terminate()
        time.sleep(2)
    print("ESITO:", "OK" if ok else "FALLITO")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
