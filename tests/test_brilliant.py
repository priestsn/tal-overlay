"""Batterie di prova del classificatore 'brilliant' / gulf umano."""
import sys

sys.path.insert(0, "server")
from tal_engine import TalEngine  # noqa: E402

CASES = [
    (
        "startpos (niente da sacrificare)",
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    ),
    (
        "Légal: 5.Nxe5!! (donna in pasto)",
        "rn1qkbnr/ppp2p1p/3p2p1/4p3/2B1P1b1/2N2N2/PPPP1PPP/R1BQK2R w KQkq - 0 5",
    ),
    (
        "Greco/classica: Bxh7+ (dono greco)",
        "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP2BPPP/R2QKB1R w KQ - 0 1",
    ),
    (
        "Tal-like: posizione con sacrificio di donna su h5",
        "r1b2rk1/pp2qppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R1BQ1RK1 w - - 0 1",
    ),
    (
        "Finale semplice senza tatticismi",
        "8/5pk1/6p1/8/3K4/5P2/6P1/8 w - - 0 1",
    ),
]


def show(te, label, fen, rating, mode):
    r = te.analyze(fen, multipv=6, time_s=1.6, rating=rating, mode=mode)
    print(f"\n=== {label}  [rating {rating}, mode {mode}]")
    print(
        f"    eval_before {r['eval_before']}  soglia sac {r['sacrifice_threshold']}"
        f"  brillanti {r['brilliant_count']}  ms {r['time_ms']}"
    )
    if not r["moves"]:
        print("    ->", r.get("note"))
    for m in r["moves"][:5]:
        f = m["features"]
        print(
            f"    {m['san']:7} cp={m['cp']} mate={m['mate']} sac={f['sacrifice']:4} "
            f"shallow={m['shallow_cp']} gulf={m['gulf']:4} "
            f"brill={m['brilliant_score']:.2f} {'!!' if m['brilliant'] else '  '} {m['tags']}"
        )


def main():
    te = TalEngine()
    try:
        for label, fen in CASES:
            show(te, label, fen, 1200, "spettacolo")
        print("\n\n######## solo mosse assurde, rating basso vs alto ########")
        fen = CASES[1][1]
        show(te, CASES[1][0], fen, 800, "brilliant")
        show(te, CASES[1][0], fen, 2400, "brilliant")
        show(te, CASES[0][0], CASES[0][1], 1200, "brilliant")
    finally:
        te.quit()


if __name__ == "__main__":
    main()
