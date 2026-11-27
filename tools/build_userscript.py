#!/usr/bin/env python3
"""
build_userscript.py — genera la versione Tampermonkey dell'overlay a partire
dalla STESSA sorgente dell'estensione (ext/content.js): un solo codice da
manutenere, due modi di installarlo.

    python tools/build_userscript.py

Produce userscript/tal-overlay.user.js
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "ext", "content.js")
OUT_DIR = os.path.join(ROOT, "userscript")
OUT = os.path.join(OUT_DIR, "tal-overlay.user.js")

HEADER = """// ==UserScript==
// @name         Tal Overlay — mosse brillanti su chess.com
// @namespace    kx100.tal-overlay
// @version      2.9.0
// @description  Legge la scacchiera di chess.com, analizza SOLO le mosse del giocatore (gambetti e trappole) e prevede la mossa dell'avversario con Maia-2.
// @author       kx100
// @match        https://www.chess.com/*
// @match        https://chess.com/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @connect      localhost
// @connect      *
// @run-at       document-idle
// @noframes
// ==/UserScript==

"""


def main():
    with open(SRC, encoding="utf-8") as f:
        body = f.read()
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(HEADER)
        f.write(body)
    size = os.path.getsize(OUT)
    print(f"scritto {OUT} ({size} byte, {len(body.splitlines())} righe di logica)")


if __name__ == "__main__":
    main()
