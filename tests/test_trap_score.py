"""La trappola di libro deve battere la mossa normale, non il contrario."""
import sys

sys.path.insert(0, "server")
import chess  # noqa: E402
from tal_engine import TalEngine  # noqa: E402

# dopo 1.e4 e5 2.Nf3 Nc6 3.Bc4 — nero muove
FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 0 3"


def main():
    te = TalEngine(threads=3, maia=True)
    try:
        assert te.maia.wait(60)
        b = chess.Board(FEN)
        res = {}
        for san in ("Nd4", "Nf6", "Bc5"):
            t = te.trap_index(b, b.parse_san(san), time_s=0.15, maia_elo=900)
            res[san] = t
            print(f"  {san:4} exp_loss={t['expected_loss']:6.1f} trap={t['trap']:.2f} "
                  f"blunder={t['blunder_pct']:.1f}% src={t['source']}")
        assert res["Nd4"]["trap"] > res["Nf6"]["trap"], "la trappola non batte la main line"
        assert res["Nd4"]["trap"] > res["Bc5"]["trap"], "la trappola non batte la main line"
        assert 0.0 <= res["Nd4"]["trap"] <= 1.0
        assert res["Nd4"]["source"] == "maia"
        print("OK")
    finally:
        te.quit()


if __name__ == "__main__":
    main()
