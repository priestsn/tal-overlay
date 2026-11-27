#!/usr/bin/env python3
"""
trap_book.py — libro di aperture gambetto.

Regola: niente main line. Solo linee che offrono materiale nei primi tratti e
che hanno una trappola nota. Le posizioni sono indicizzate per EPD (posizione +
tratto + arrocco + en passant), quindi:
  - valgono sia da bianco sia da nero (chi ha il tratto e' dentro la chiave);
  - funzionano attraverso le trasposizioni.

Uso:
    from trap_book import book_move
    entry = book_move(board)      # None se la posizione non e' nel libro
    entry["san"], entry["name"]   # mossa da giocare e nome della linea
"""

from __future__ import annotations

import chess

# SAN senza +/#/!/? : cosi' il test verifica solo la legalita' della mossa.
LINES = [
    {"name": "Gambetto di Re (Muzio)",
     "moves": "e4 e5 f4 exf4 Nf3 g5 Bc4 g4 O-O gxf3 Qxf3 Qf6 e5 Qxe5 d3 Bh6 "
              "Nc3 Ne7 Nd5 Nbc6 Bxf4"},
    {"name": "Wing Gambit (vs Siciliana)",
     "moves": "e4 c5 b4 cxb4 a3 bxa3 Nxa3"},
    {"name": "Halloween",
     "moves": "e4 e5 Nf3 Nc6 Nxe5 Nxe5 d4"},
    {"name": "Danese",
     "moves": "e4 e5 d4 exd4 c3 dxc3 Bc4 cxb2 Bxb2"},
    {"name": "Evans",
     "moves": "e4 e5 Nf3 Nc6 Bc4 Bc5 b4 Bxb4 c3 Ba5 d4"},
    {"name": "Cochrane (vs Petroff)",
     "moves": "e4 e5 Nf3 Nf6 Nxe5 d6 Nxf7 Kxf7 Bc4 Ke7"},
    {"name": "Grob",
     "moves": "g4 d5 Bg2 Bxg4 c4"},
    {"name": "Smith-Morra",
     "moves": "e4 c5 d4 cxd4 c3"},
    {"name": "Englund (da nero)",
     "moves": "d4 e5 dxe5 Nc6 Nf3 Qe7 Bf4 Qb4 Bd2 Qxb2 Bc3 Bb4 Qd2 Bxc3 Qxc3 Qc1"},
    {"name": "Blackburne Shilling (da nero)",
     "moves": "e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5 Nxf7 Qxg2 Rf1 Qxe4 Be2 Nf3"},
    {"name": "Traxler (da nero)",
     "moves": "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 Bc5 Bxf7 Ke7"},
    {"name": "Gambetto Lettone (da nero)",
     "moves": "e4 e5 Nf3 f5 Nxe5 Qf6 d4 d6 Nc4 fxe4"},
    {"name": "Gambetto di From (da nero)",
     "moves": "f4 e5 fxe5 d6 exd6 Bxd6 Nf3 g5"},
    {"name": "Budapest (da nero)",
     "moves": "d4 Nf6 c4 e5 dxe5 Ng4 Bf4 Nc6 Nf3 Bb4"},
    {"name": "Controgambetto Albin (da nero)",
     "moves": "d4 d5 c4 e5 dxe5 d4 Nf3 Nc6 a3 Bg4"},
    {"name": "Gambetto Elefante (da nero)",
     "moves": "e4 e5 Nf3 d5 exd5 Bd6"},
]


def _index() -> dict:
    idx: dict = {}
    for line in LINES:
        board = chess.Board()
        for san in line["moves"].split():
            move = board.parse_san(san)
            # la prima linea che arriva alla posizione la possiede
            idx.setdefault(board.epd(), {
                "san": board.san(move),
                "uci": move.uci(),
                "name": line["name"],
            })
            board.push(move)
    return idx


BOOK = _index()


def book_move(board: chess.Board) -> dict | None:
    """Colpo di libro per questa posizione, o None."""
    return BOOK.get(board.epd())
