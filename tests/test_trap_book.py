"""Controlla che il libro dei gambetti sia legale e indicizzato bene."""
import sys

sys.path.insert(0, "server")
import chess  # noqa: E402
from trap_book import BOOK, LINES, book_move  # noqa: E402


def after(prefix: str) -> chess.Board:
    b = chess.Board()
    for san in prefix.split():
        b.push_san(san)
    return b


def main():
    # 1. ogni linea e' legale dall'inizio alla fine
    for line in LINES:
        b = chess.Board()
        for san in line["moves"].split():
            b.push_san(san)          # solleva se illegale
        assert line["name"], "linea senza nome"

    # 2. indice costruito su tutte le posizioni
    assert len(BOOK) == 112, f"posizioni indicizzate: {len(BOOK)} (attese 112)"

    # 3. i colpi di libro attesi (confronto per uci: il SAN puo' avere +/#)
    def expect(prefix, san):
        b = after(prefix)
        want = b.parse_san(san).uci()
        got = book_move(b)
        assert got is not None and got["uci"] == want, f"[{prefix}] atteso {san}, libro dice {got}"
        return got

    expect("", "e4")                                    # bianco, 1a mossa
    expect("e4 e5", "f4")                               # Gambetto di Re
    expect("d4", "e5")                                  # Englund, da nero
    expect("e4 c5", "b4")                               # Wing
    expect("e4 e5 Nf3 Nc6", "Nxe5")                     # Halloween
    expect("e4 e5 Nf3 Nc6 Bc4 Bc5", "b4")               # Evans
    expect("e4 e5 Nf3 Nc6 Bc4 Nf6", "Ng5")              # Traxler / Fried Liver
    expect("e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 Bc5", "Bxf7")     # Traxler
    expect("d4 d5 c4 e5 dxe5", "d4")                    # Albin
    expect("g4 d5", "Bg2")                              # Grob
    assert expect("e4 e5 Nf3 Nc6 Bc4 Bc5", "b4")["name"] == "Evans"

    # 4. posizione fuori libro -> None
    assert book_move(after("e4 e5 Nf3 Nc6 Bb5")) is None
    print(f"OK — {len(LINES)} linee, {len(BOOK)} posizioni indicizzate")


if __name__ == "__main__":
    main()
