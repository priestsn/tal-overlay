"""Previsione della mossa avversaria: Maia se pronta, altrimenti Stockfish."""
import sys

sys.path.insert(0, "server")
import chess  # noqa: E402
from tal_engine import TalEngine  # noqa: E402

FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 3"


def main():
    te = TalEngine(threads=3, maia=True)
    try:
        assert te.maia.wait(60), "Maia non si e' caricata"
        r = te.predict(FEN, elo=1200)
        print(f"source={r['source']} ms={r['time_ms']} top={[(t['san'], t['pct']) for t in r['top']]}")
        assert r["source"] in ("maia", "stockfish")
        assert r["turn"] == "black"
        assert 1 <= len(r["top"]) <= 3
        board = chess.Board(FEN)
        for t in r["top"]:
            assert chess.Move.from_uci(t["uci"]) in board.legal_moves
            assert t["san"] == board.san(chess.Move.from_uci(t["uci"]))
            assert len(t["from"]) == 2 and len(t["to"]) == 2   # servono per la freccia
        if r["source"] == "maia":
            assert r["top"][0]["pct"] > 10, "una risposta umana cosi' improbabile e' sospetta"
            assert all(t["pct"] is not None for t in r["top"])
        # la posizione di partenza: qui il bianco non ha una "risposta ovvia"
        r2 = te.predict(chess.STARTING_FEN, elo=1200)
        assert r2["turn"] == "white" and r2["top"]
        print("OK")
    finally:
        te.quit()


if __name__ == "__main__":
    main()
