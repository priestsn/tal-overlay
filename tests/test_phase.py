"""Solo le mie mosse; se tocca a lui, previsione. E i gambetti vengono prima."""
import sys

sys.path.insert(0, "server")
import chess  # noqa: E402
from tal_engine import TalEngine  # noqa: E402


def fen(prefix: str) -> str:
    b = chess.Board()
    for san in prefix.split():
        b.push_san(san)
    return b.fen()


AFTER_Bc4 = fen("e4 e5 Nf3 Nc6 Bc4")          # nero muove
AFTER_Bc5 = fen("e4 e5 Nf3 Nc6 Bc4 Bc5")      # bianco muove, Evans


def main():
    te = TalEngine(threads=3, maia=True)
    try:
        assert te.maia.wait(60)

        # 1. tocca a lui: SI mostrano comunque le mie mosse (calcolate dopo la
        #    sua mossa piu' probabile) + la sua. Richiesta esplicita dell'utente.
        #    (dopo 3.Bc4 muove il nero, quindi io sono il bianco)
        r = te.analyze(AFTER_Bc4, my_color="white", multipv=3, time_s=0.15)
        assert r["phase"] == "opponent", r.get("phase")
        assert r["moves"], "in fase avversario mancano le MIE mosse"
        assert r["prediction"]["top"], "manca la previsione"
        pa = r["prediction_after"]
        assert pa and pa["top"] and pa["after"] is None, pa
        print("tocca a lui -> lui:", pa["top"][0]["san"],
              "| mie mosse:", [m["san"] for m in r["moves"][:3]])

        # 2. tocca a me: libro (b4, Evans) prima di tutto
        r = te.analyze(AFTER_Bc5, my_color="white", multipv=3, time_s=0.2,
                       traps=True, trap_time=0.10, gambit_tolerance=250, mode="gambit")
        assert r["phase"] == "me"
        assert r["moves"], "nessuna mossa consigliata"
        first = r["moves"][0]
        assert first["san"] == "b4", f"prima mossa {first['san']} invece del gambetto"
        assert first["book"] == "Evans", first["book"]
        assert first["style_score"] > 0
        assert "GAMBETTO" in first["tags"]
        # nessun dono regalato in vetrina: ogni mossa costa al massimo ~1.5 pedoni
        for m in r["moves"]:
            assert (m["cp"] or 0) > -150, f"dono non pagato in vetrina: {m['san']} {m['cp']}"
        assert first["why"], "manca la spiegazione della prima mossa"
        print("perche':", first["why"])
        print("me:", first["san"], first["book"], first["style_score"], first["tags"])

        # 3. compatibilita': senza my_color il vecchio comportamento resta
        r = te.analyze(AFTER_Bc5, multipv=3, time_s=0.15)
        assert r["phase"] == "me" and r["moves"]
        print("legacy ok:", r["moves"][0]["san"])
        print("OK")
    finally:
        te.quit()


if __name__ == "__main__":
    main()
