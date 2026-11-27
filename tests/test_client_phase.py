"""Verifica il pannello a due fasi su una scacchiera di prova servita dal
server locale (stessa origine, quindi il ramo fetch funziona).

Caso 1: dopo 3.Bc4 muove il nero, io sono il bianco -> "tocca a lui" + previsione.
Caso 2: dopo 2...Nc6 muove il bianco -> "tocca a te" + gambetto di libro.
"""
import base64
import json
import subprocess
import sys
import time
import urllib.request

import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = r"C:\Users\boh\AppData\Local\hermes\cache\scratch\talprof_cp"
PORT = 9233
BASE = "http://127.0.0.1:8188"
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


SNAP = """(() => {
  const h = document.getElementById('tal-overlay-host');
  if (!h) return {overlay: false};
  const s = h.shadowRoot;
  return {
    io: (s.querySelector('#mycol') || {}).textContent || null,
    phaseLabel: (s.querySelector('.list .hint') || {}).textContent || null,
    stat: s.querySelector('#stat').textContent,
    err: (s.querySelector('.err') || {}).textContent || null,
    rows: [...s.querySelectorAll('.row')].map(r => r.innerText.replace(/\\n/g, ' | ')),
    hints: [...s.querySelectorAll('.list .hint')].map(h => h.textContent.trim()),
    why: [...s.querySelectorAll('.why')].map(w => ({txt: w.textContent.trim(), open: w.classList.contains('open')})),
    arrows: s.querySelectorAll('#arrows g').length,
    data: window.__talLastData || null,
    body: window.__talLastBody || null,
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

        casi = [
            # (etichetta, query, turno atteso, fase attesa, prima mossa attesa)
            ("fase avversario",
             "/demo?fen=r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R%20b%20KQkq%20-%200%203"
             "&me=white&plies=e4,e5,Nf3,Nc6,Bc4",
             "SE GIOCA Nf6, TU GIOCHI", "opponent", "Ng5"),
            ("fase mia",
             "/demo?fen=r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R%20w%20KQkq%20-%200%203"
             "&me=white&plies=e4,e5,Nf3,Nc6",
             "LE TUE MOSSE", "me", None),
        ]

        for label, query, want_turn, want_phase, want_san in casi:
            tid = b.call("Target.createTarget", url=BASE + query)["targetId"]
            time.sleep(2.5)
            p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
            p.call("Runtime.enable")
            p.call("Page.enable")
            p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
                   deviceScaleFactor=1, mobile=False)
            p.js(f"try{{localStorage.clear(); localStorage.setItem('tal:srv','{BASE}')}}catch(e){{}}")
            p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)
            snap = {}
            for _ in range(40):          # fino a 8 s: veloce + approfondita con trappole
                time.sleep(0.2)
                snap = p.js(SNAP)
                if snap.get("rows") and "veloce" not in (snap.get("stat") or ""):
                    break
            print(f"\n--- {label}")
            print(json.dumps(snap, indent=2, ensure_ascii=False)[:1200])
            try:
                assert snap.get("io"), "overlay non montato"
                assert want_turn in (snap.get("phaseLabel") or ""), f"fase mostrata: {snap.get('phaseLabel')}"
                assert (snap.get("data") or {}).get("phase") == want_phase, snap.get("data")
                assert snap.get("rows"), "pannello vuoto"
                if want_san:
                    assert want_san in snap["rows"][0], snap["rows"][0]
                    assert "GAMBETTO" in snap["rows"][0], "manca il tag GAMBETTO"
                else:
                    # nessun dono regalato: niente pezzi in meno in vetrina
                    for r in snap["rows"]:
                        ev = r.split("|")[1].strip() if "|" in r else ""
                        try:
                            v = float(ev.replace("+", ""))
                        except ValueError:
                            continue
                        assert v > -1.5, f"mossa che regala materiale in vetrina: {r}"
                assert any("lui gioca" in h for h in snap["hints"]), "manca la riga con la sua mossa"
                assert any(w["txt"] for w in snap["why"]), "manca la spiegazione in pagina"
                assert any(w["open"] for w in snap["why"]), "la spiegazione della prima mossa deve essere aperta"
                # frecce solo quando le mosse sono giocabili adesso
                if want_phase == "opponent":
                    assert snap.get("arrows", 0) == 0, "frecce su una posizione ipotetica"
                else:
                    assert snap.get("arrows", 0) >= 1, "nessuna freccia"
                assert snap["body"].get("my_color") == "white", snap.get("body")
            except AssertionError as e:
                ok = False
                print("  TEST FALLITO:", e)
            d = p.call("Page.captureScreenshot", format="png")
            if d.get("data"):
                out = rf"C:\Users\boh\chess-tal\tests\client_phase_{want_phase}.png"
                open(out, "wb").write(base64.b64decode(d["data"]))
                print("  screenshot:", out)

        # --- 3. il pulsante "io gioco" inverte il colore e rifa' l'analisi
        tid = b.call("Target.createTarget",
                     url=BASE + casi[1][1])["targetId"]
        time.sleep(2.5)
        p = WS(f"ws://127.0.0.1:{PORT}/devtools/page/{tid}")
        p.call("Runtime.enable")
        p.call("Emulation.setDeviceMetricsOverride", width=1500, height=1000,
               deviceScaleFactor=1, mobile=False)
        p.js(f"try{{localStorage.clear(); localStorage.setItem('tal:srv','{BASE}')}}catch(e){{}}")
        p.call("Runtime.evaluate", expression=body, returnByValue=True, awaitPromise=True)
        for _ in range(40):
            time.sleep(0.2)
            s = p.js(SNAP)
            if s.get("rows") and "veloce" not in (s.get("stat") or ""):
                break
        before = (s.get("body") or {}).get("my_color")
        p.js("document.getElementById('tal-overlay-host').shadowRoot.querySelector('#mycol').click()")
        time.sleep(2.5)
        s2 = p.js(SNAP)
        after = (s2.get("body") or {}).get("my_color")
        print(f"\n--- pulsante io gioco: {before} -> {after}  ({s2.get('phaseLabel')})")
        try:
            assert before == "white" and after == "black", (before, after)
            assert (s2.get("data") or {}).get("phase") == "opponent", s2.get("data")
        except AssertionError as e:
            ok = False
            print("  TEST FALLITO (pulsante io gioco):", e)
    finally:
        proc.terminate()
        time.sleep(2)

    print("\nESITO:", "OK" if ok else "FALLITO")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
