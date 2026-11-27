"""Regressione: mai un dono non pagato in vetrina.

La posizione del caso reale (1.e4 d5 2.exd5 c6 3.dxc6 Bg4): il pannello
consigliava Bb5 a +3.06 mentre Qxg4 valeva +8.18 — 5 pedoni buttati.
"""
import sys

sys.path.insert(0, "server")
import chess  # noqa: E402
from tal_engine import TalEngine, pays_off  # noqa: E402

FEN_CASO = "rn1qkbnr/pp2pppp/2P5/8/6b1/8/PPPP1PPP/RNBQKBNR w KQkq - 1 4"
FEN_EVANS = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4"


def check(te, fen, elo, label):
    r = te.analyze(fen, my_color="white", multipv=4, time_s=0.4, rating=elo,
                   maia=True, traps=True, mode="gambit")
    best = r["best"]["cp"] if r["best"]["cp"] is not None else 0
    print(f"\n=== {label} (Elo {elo}) — best {r['best']['san']} {best}")
    assert r["moves"], "pool vuoto"
    for m in r["moves"]:
        loss = best - (m["cp"] if m["cp"] is not None else best)
        print(f"  {m['san']:6} cp={m['cp']:>6} loss={loss:>4} trap={m['trap']:.2f} "
              f"+{m['trap_loss']:<4} {(m['why'] or '')[:60]}")
        assert pays_off(m, loss), f"dono non pagato in vetrina: {m['san']} (loss {loss})"
    # la prima riga non deve essere peggiore di ~1.5 pedoni
    first = r["moves"][0]
    assert (first["cp"] or 0) > best - 150, f"prima riga scadente: {first['san']}"
    print("  OK")


def main():
    te = TalEngine(threads=3, maia=True)
    try:
        assert te.maia.wait(60)
        check(te, FEN_CASO, 2200, "caso reale: dopo 3...Bg4")
        check(te, FEN_EVANS, 1200, "Evans")
        check(te, chess.STARTING_FEN, 1200, "posizione iniziale")
        print("\nOK")
    finally:
        te.quit()


if __name__ == "__main__":
    main()
