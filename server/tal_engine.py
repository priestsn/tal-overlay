#!/usr/bin/env python3
"""
tal_engine.py - motore "alla Tal": analizza una posizione con Stockfish (MultiPV)
e riordina le mosse per spettacolarita': sacrifici, scacchi, attacco al re,
posizioni forzanti. Solo mosse che restano (quasi) giuste: niente blunder.

Uso da libreria:
    te = TalEngine()
    res = te.analyze(fen, multipv=6, time_s=1.5)
"""

from __future__ import annotations

import os
import threading
import time

import chess
import chess.engine

from maia_bridge import MaiaBridge
from trap_book import book_move

VAL = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 20000,
}

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ENGINE = os.path.join(
    HERE, "..", "engine", "stockfish", "stockfish-windows-x86-64-universal.exe"
)


# --------------------------------------------------------------------------- #
# geometria / valutazioni statiche
# --------------------------------------------------------------------------- #
def king_zone(board: chess.Board, color: bool) -> list[int]:
    """Le 9 caselle intorno al re (piu' le due davanti, per l'attacco)."""
    k = board.king(color)
    if k is None:
        return []
    f, r = chess.square_file(k), chess.square_rank(k)
    out = []
    for ff in range(max(0, f - 1), min(7, f + 1) + 1):
        for rr in range(max(0, r - 1), min(7, r + 1) + 1):
            out.append(chess.square(ff, rr))
    # due caselle nella direzione del campo avversario
    step = 1 if color == chess.WHITE else -1
    for ff in (f - 1, f, f + 1):
        rr = r + 2 * step
        if 0 <= ff <= 7 and 0 <= rr <= 7:
            out.append(chess.square(ff, rr))
    return out


def zone_pressure(board: chess.Board, color: bool, squares: list[int]) -> int:
    """Quanti nostri pezzi (non pedoni) battono la zona del re nemico."""
    zone = set(squares)
    n = 0
    for sq, pc in board.piece_map().items():
        if pc.color != color or pc.piece_type == chess.PAWN:
            continue
        if board.attacks(sq) & zone:
            n += 1 if pc.piece_type != chess.QUEEN else 2
    return n


def hanging_material(board: chess.Board, we: bool) -> int:
    """
    Materiale nostro 'appeso' sulla scacchiera: quanto l'avversario puo'
    guadagnare con una cattura, indipendentemente da chi ha il tratto.
    (Usare board.legal_moves qui e' sbagliato: sono le mosse di chi muove.)
    """
    them = not we
    total = 0
    for sq, pc in board.piece_map().items():
        if pc.color != we or pc.piece_type == chess.KING:
            continue
        attackers = board.attackers(them, sq)
        if not attackers:
            continue
        virtue = VAL[pc.piece_type]
        defended = bool(board.attackers(we, sq))
        best_gain = 0
        for a_sq in attackers:
            attacker = board.piece_at(a_sq)
            if attacker is None:
                continue
            cost = VAL[attacker.piece_type] if defended else 0
            best_gain = max(best_gain, virtue - cost)
        total += max(0, best_gain)
    return total


# --------------------------------------------------------------------------- #
# features per mossa
# --------------------------------------------------------------------------- #
def move_features(board: chess.Board, move: chess.Move) -> dict:
    """Analizza la posizione DOPO la mossa candidata."""
    we = board.turn
    gave_cp = 0
    if board.is_capture(move):
        victim = board.piece_at(move.to_square)
        if victim:
            gave_cp -= VAL[victim.piece_type]
        if board.is_en_passant(move):
            gave_cp -= VAL[chess.PAWN]

    pre_pressure = zone_pressure(board, board.turn, king_zone(board, not board.turn))
    pre_opp_mobility = board.legal_moves.count()
    pre_hanging = hanging_material(board, we)
    pre_material = piece_material(board)
    pre_potential = sacrifice_potential(board, we)

    board.push(move)
    try:
        offered = hanging_material(board, we)
        moved_piece = board.piece_at(move.to_square)
        exposed = 0
        is_check = board.is_check()
        opp_king_zone = king_zone(board, not we)
        pressure = zone_pressure(board, we, opp_king_zone)
        opp_moves = board.legal_moves.count()
        # il pezzo appena mosso e' esposto a una cattura vantaggiosa?
        if moved_piece is not None:
            attackers = board.attackers(not we, move.to_square)
            if attackers:
                defended = bool(board.attackers(we, move.to_square))
                cost = VAL[moved_piece.piece_type]
                for a_sq in attackers:
                    att = board.piece_at(a_sq)
                    if att is None:
                        continue
                    exposed = max(exposed, cost - (VAL[att.piece_type] if defended else 0))
                exposed = max(0, exposed)
        # promozione?
        promo = 1 if move.promotion else 0
        # pezzi nostri che restano 'carichi' verso il re
        our_zone_pressure = zone_pressure(board, not we, king_zone(board, we))
        potential = sacrifice_potential(board, we)
        post_material = piece_material(board)
    finally:
        board.pop()

    # Il sacrificio e' cio' che la MOSSA crea: materiale lasciato in pasto in
    # piu' di prima (non i pezzi che erano gia' appesi) piu' il pezzo appena
    # mosso, meno quello che abbiamo preso.
    created = max(exposed, max(0, offered - pre_hanging))
    sacrifice = max(0, created + gave_cp)

    return {
        "sacrifice": sacrifice,
        "captured": max(0, -gave_cp),
        "check": is_check,
        "advance": (chess.square_rank(move.to_square)
                    - chess.square_rank(move.from_square)) * (1 if we == chess.WHITE else -1),
        "king_pressure": pressure - pre_pressure,   # quanto PEGGIORA la mossa la difesa del re
        "king_pressure_abs": pressure,
        "opp_mobility": opp_moves,
        "opp_mobility_drop": pre_opp_mobility - opp_moves,
        "own_exposure": our_zone_pressure,
        "promotion": promo,
        "hanging_pre": pre_hanging,
        "hanging_post": offered,
        "potential": potential,              # materia prima per sacrifici DOPO la mossa
        "potential_gain": round(potential - pre_potential, 3),
        # vero se la mossa fa sparire almeno un pezzo per parte (scambio):
        # semplifica la posizione e non e' un "attacco"
        "simplifies": (pre_material - post_material) >= 500,
    }


def aggression(feat: dict) -> float:
    """0..~1, quanto la mossa e' 'da Tal'."""
    sac = min(feat["sacrifice"], 1200) / 1200.0
    chunks = 0.0
    if feat["check"]:
        chunks += 0.18
    dp = feat["king_pressure"]
    if dp > 0:
        chunks += min(dp, 6) / 6.0 * 0.30
    # poche risposte legali / mobilita' avversaria tagliata = mossa forzante
    chunks += max(0.0, (25 - feat["opp_mobility"]) / 25.0) * 0.16
    chunks += min(max(0, feat["opp_mobility_drop"]), 12) / 12.0 * 0.12
    if feat["own_exposure"] <= 2:
        chunks += 0.05  # re relativamente al sicuro: gioco pulito
    if feat["promotion"]:
        chunks += 0.10
    return round(min(1.0, 0.62 * sac + chunks), 3)


def tags_for(feat: dict, score_cp, mate, eval_best_cp, is_best: bool) -> list[str]:
    tags = []
    if mate is not None:
        tags.append(f"MATTO in {abs(mate)}")
    if feat["sacrifice"] >= 880:
        tags.append("DONO DI DONNA")
    elif feat["sacrifice"] >= 480:
        tags.append("DONO DI TORRE")
    elif feat["sacrifice"] >= 300:
        tags.append("DONO DI PEZZO")
    elif feat["sacrifice"] >= 190:
        tags.append("SACRIFICIO")
    if feat["sacrifice"] >= 300 and is_best:
        tags.append("GENIALE")
    if feat["check"]:
        tags.append("SCACCO")
    if feat["simplifies"]:
        # scambiare pezzi semplifica: non e' un attacco, anche se il re
        # avversario resta scoperto
        tags.append("SEMPLIFICA")
    else:
        if feat["king_pressure"] >= 3 and feat["king_pressure_abs"] >= 3:
            tags.append("RE SCOPINATO")
        elif feat["king_pressure"] >= 1 and feat["king_pressure_abs"] >= 2:
            tags.append("ATTACCO")
    if feat["opp_mobility"] <= 6:
        tags.append("FORZANTE")
    elif feat["opp_mobility_drop"] >= 8 and not feat["simplifies"]:
        tags.append("RESTRINGE")
    if feat["potential"] >= 0.55:
        tags.append("SPAZIO PER SACRIFICARE")
    if feat["promotion"]:
        tags.append("PROMOZIONE")
    if score_cp is not None and eval_best_cp is not None and score_cp < eval_best_cp - 100:
        tags.append("rischiosa")
    return tags


def sacrifice_threshold(rating: int) -> int:
    """chess.com e' piu' generoso con i giocatori bassi: a 800 Elo anche un
    pedone offerto conta come 'piece sacrifice', a 2200 serve un pezzo."""
    if rating < 900:
        return 80
    if rating < 1400:
        return 140
    if rating < 1800:
        return 180
    if rating < 2200:
        return 220
    return 280


def is_brilliant(row: dict, eval_before_cp, threshold: int, tol: int) -> bool:
    """
    Definizione chess.com (Classification V2, febbraio 2026):
      - e' un sacrificio di pezzo 'buono'
      - e' la mossa migliore o quasi
      - non ti mette in posizione brutta
      - non eri gia' completamente vincente senza quella mossa
    """
    f = row["features"]
    cp = row["cp"]
    mate = row["mate"]
    # 1. sacrificio di pezzo (non un pedone, salvo rating bassissimi)
    if f["sacrifice"] < threshold:
        return False
    # 2. migliore o quasi
    if mate is not None:
        if mate < 0:
            return False
    else:
        if cp is None or row["gap_from_best"] > tol:
            return False
    # 3. dopo la mossa non sei male
    if mate is None and cp is not None and cp < -50:
        return False
    # 4. non eri gia' vinto prima
    if eval_before_cp is not None and eval_before_cp > 350 and (cp or 0) <= eval_before_cp:
        return False
    return True


def piece_material(board: chess.Board) -> int:
    """Materiale totale dei pezzi (senza pedoni e re): misura di quanto e'
    'ricca' la posizione. Se scende molto, la mossa ha semplificato."""
    return sum(
        VAL[pc.piece_type]
        for pc in board.piece_map().values()
        if pc.piece_type not in (chess.PAWN, chess.KING)
    )


def sacrifice_potential(board: chess.Board, we: bool) -> float:
    """
    0..1, quanta 'materia prima' c'e' in questa posizione per un sacrificio:
    pezzi che battono il re nemico, invasori nella metà avversaria, linee
    aperte e materiale ancora sulla scacchiera da bruciare.
    E' il criterio con cui l'engine sceglie fra mosse equivalenti: meglio la
    posizione che domani mi permette un sacrificio di quella che semplifica.
    """
    them = not we
    k = board.king(them)
    if k is None:
        return 0.0
    zone = set(king_zone(board, them))

    attackers = 0
    invaders = 0
    mat = 0
    for sq, pc in board.piece_map().items():
        if pc.piece_type == chess.KING:
            continue
        if pc.piece_type != chess.PAWN:
            mat += VAL[pc.piece_type]
        if pc.color != we or pc.piece_type == chess.PAWN:
            continue
        if board.attacks(sq) & zone:
            attackers += 1 if pc.piece_type != chess.QUEEN else 2
        r = chess.square_rank(sq)
        if (we == chess.WHITE and r >= 4) or (we == chess.BLACK and r <= 3):
            invaders += 1

    # colonne semiaperte con torre/regina: linee di attacco pronte
    own_pawn_files = {
        chess.square_file(sq)
        for sq, pc in board.piece_map().items()
        if pc.color == we and pc.piece_type == chess.PAWN
    }
    open_lines = 0
    for sq, pc in board.piece_map().items():
        if pc.color != we or pc.piece_type not in (chess.ROOK, chess.QUEEN):
            continue
        if chess.square_file(sq) not in own_pawn_files:
            open_lines += 1
        if pc.piece_type == chess.QUEEN and board.attacks(sq) & zone:
            open_lines += 1

    score = (
        0.30 * min(attackers, 6) / 6.0
        + 0.25 * min(invaders, 5) / 5.0
        + 0.20 * min(open_lines, 4) / 4.0
        + 0.25 * min(mat, 8000) / 8000.0
    )
    return round(min(1.0, score), 3)


def material_cp(board: chess.Board, we: bool) -> int:
    """Bilancio materiale dal nostro punto di vista: quello che vede un umano
    che conta solo i pezzi, senza calcolare combinazioni."""
    tot = 0
    for _sq, pc in board.piece_map().items():
        if pc.piece_type == chess.KING:
            continue
        v = VAL[pc.piece_type]
        tot += v if pc.color == we else -v
    return tot


def human_gulf(deep_cp, shallow_cp) -> int:
    """
    Quanto la mossa 'sembra brutta' a chi calcola poco e buona a chi calcola
    tanto. E' la firma delle mosse brillanti secondo la ricerca sulle
    valutazioni umane (Zaidi & Guerzhoy 2024): a 10 nodi Maia le vede perdenti,
    a 100 nodi vincenti.
    """
    if deep_cp is None or shallow_cp is None:
        return 0
    return max(0, int(deep_cp) - int(shallow_cp))


def brilliant_score(row: dict, gulf: int, eval_before_cp) -> float:
    """0..1, quanto la mossa e' 'assurda' nel senso di chess.com."""
    sac = min(row["features"]["sacrifice"], 1200) / 1200.0
    g = min(gulf, 400) / 400.0
    atk = min(row["features"]["king_pressure"] + (2 if row["features"]["check"] else 0), 6) / 6.0
    forcing = min(max(0, row["features"]["opp_mobility_drop"]), 12) / 12.0
    score = 0.40 * sac + 0.30 * g + 0.20 * atk + 0.10 * forcing
    return round(min(1.0, score), 3)


def classify_attr(row: dict, threshold: int) -> str:
    """Categoria principale della mossa: decide il COLORE della freccia."""
    f = row["features"]
    if row.get("mate") is not None and row["mate"] > 0:
        return "matto"
    if row.get("brilliant"):
        return "geniale"
    if f["simplifies"]:
        return "semplifica"
    if f["sacrifice"] >= max(150, threshold // 2):
        return "sacrificio"
    if f["check"] or f["king_pressure"] >= 1:
        return "attacco"
    if f["potential"] >= 0.55:
        return "potenziale"
    return "solida"


# --------------------------------------------------------------------------- #
# engine wrapper
# --------------------------------------------------------------------------- #
def _cp_of(r: dict) -> int:
    if r.get("mate") is not None:
        return 100000 if r["mate"] > 0 else -100000
    return r.get("cp") if r.get("cp") is not None else -100000


def pays_off(r: dict, loss: int) -> bool:
    """Un dono si propone solo se qualcosa lo ripaga.

    `loss` = centipedoni persi rispetto alla mossa migliore. Un pedone (fino a
    ~150 cp) e' il prezzo normale di un gambetto; oltre servono la trappola
    (l'avversario sbaglia e mi restituisce cp), il matto, oppure il fatto che
    resto comunque nettamente meglio (+4 pedoni): in una posizione vinta
    osare non costa niente.
    """
    if loss < 150:
        return True
    if r.get("mate") is not None and r["mate"] > 0:
        return True
    if _cp_of(r) >= 400 and loss <= 300:
        return True     # resti sopra +4 e perdi poco: puoi permetterti il rischio
    gain = int(r.get("trap_loss") or 0)
    if r.get("book"):
        return (r.get("trap") or 0) >= 0.20 or gain >= loss * 0.5
    return (r.get("trap") or 0) >= 0.25 and gain >= loss * 0.7


def explain_move(r: dict, loss: int) -> str:
    """Una frase in italiano su cosa c'e' dietro la mossa: cosa offro, cosa
    spero, quanto costa. Vuota se non c'e' niente da spiegare."""
    f = r.get("features") or {}
    bits = []
    if r.get("book"):
        bits.append(f"gambetto di libro ({r['book']})")
    sac = int(f.get("sacrifice") or 0)
    if sac >= 900:
        bits.append("offro la donna")
    elif sac >= 500:
        bits.append("offro una torre")
    elif sac >= 300:
        bits.append("offro un pezzo")
    elif sac >= 100:
        bits.append("offro un pedone")
    if r.get("mate") is not None and r["mate"] > 0:
        bits.append(f"matto in {r['mate']}")
    trap = float(r.get("trap") or 0)
    trap_loss = int(r.get("trap_loss") or 0)
    if trap >= 0.10:
        bits.append(f"se accetta sbaglia nel {round(trap * 100)}% dei casi "
                    f"e mi rende ~{trap_loss} cp")
    elif sac >= 150:
        bits.append("la trappola non ripaga il dono")
    if loss >= 150 and sac < 150:
        bits.append(f"costa {loss} cp rispetto alla migliore")
    if int(f.get("king_pressure") or 0) >= 3:
        bits.append("il suo re resta scoperto")
    if int(f.get("advance") or 0) >= 3:
        bits.append("spingo avanti")
    if int(f.get("check") or 0):
        bits.append("con scacco")
    if not bits:
        return ""
    txt = "; ".join(bits)
    return txt[0].upper() + txt[1:] + "."


class TalEngine:
    def __init__(
        self,
        engine_path: str | None = None,
        threads: int = 3,
        hash_mb: int = 256,
        maia: bool = False,
        maia_model: str = "rapid",
        kind: str = "stockfish",
        lc0_args: list[str] | None = None,
    ):
        self.kind = kind
        path = engine_path or DEFAULT_ENGINE
        if not os.path.exists(path):
            raise FileNotFoundError(f"motore non trovato in {path}")
        self.lock = threading.Lock()
        self._path = path
        self._args = [path] + list(lc0_args or [])
        self._opts = {"Threads": threads}
        if kind != "lc0":
            self._opts["Hash"] = hash_mb
        self.engine = chess.engine.SimpleEngine.popen_uci(self._args, timeout=120)
        opts = {}
        try:
            if kind == "lc0":
                opts["Threads"] = threads
                opts["MultiPV"] = 4
            else:
                opts["Threads"] = threads
                opts["Hash"] = hash_mb
            self.engine.configure(opts)
        except chess.engine.EngineError:
            pass
        # Maia si carica in background: il server parte subito
        self.maia = MaiaBridge(model_type=maia_model) if maia else None

    def _restart(self):
        """Stockfish muore (exit 1) su posizioni che considera impossibili:
        lo facciamo ripartire invece di lasciare il server inutilizzabile."""
        try:
            self.engine.quit()
        except Exception:
            pass
        self.engine = chess.engine.SimpleEngine.popen_uci(self._args, timeout=120)
        try:
            self.engine.configure(self._opts)
        except chess.engine.EngineError:
            pass

    def _analyse(self, board: chess.Board, limit, multipv: int | None = None):
        """analyse con un tentativo di riavvio se il motore e' morto."""
        for attempt in (0, 1):
            try:
                if multipv:
                    return self.engine.analyse(board, limit, multipv=multipv)
                return self.engine.analyse(board, limit)
            except (chess.engine.EngineTerminatedError, chess.engine.EngineError):
                if attempt:
                    raise
                self._restart()

    def quit(self):
        try:
            self.engine.quit()
        except Exception:
            pass

    def predict(self, fen: str, elo: int = 1200, time_s: float = 0.3,
                multipv: int = 3) -> dict:
        """La mossa che l'avversario giochera' piu' probabilmente.

        Maia-2 da' le probabilita' di un umano di quell'Elo (una forward pass,
        50-100 ms); se non e' pronta si ripiega sul motore, dichiarandolo.
        """
        t0 = time.time()
        board = chess.Board(fen)
        side = "white" if board.turn == chess.WHITE else "black"
        out = {"fen": board.fen(), "turn": side, "elo": elo,
               "source": None, "top": [], "note": None}

        probs = None
        if self.maia is not None:
            if self.maia.loading:
                self.maia.wait(3.0)
            if self.maia.ready:
                try:
                    probs, _win = self.maia.move_probs(board.fen(), int(elo), int(elo))
                except Exception as e:  # pragma: no cover - dipende dall'ambiente
                    out["note"] = f"maia: {e}"

        if probs:
            out["source"] = "maia"
            for uci, p in sorted(probs.items(), key=lambda kv: -kv[1]):
                mv = chess.Move.from_uci(uci)
                if mv not in board.legal_moves:
                    continue
                out["top"].append({
                    "uci": uci,
                    "san": board.san(mv),
                    "pct": round(100.0 * float(p), 1),
                    "from": chess.square_name(mv.from_square),
                    "to": chess.square_name(mv.to_square),
                })
                if len(out["top"]) >= multipv:
                    break

        if not out["top"]:
            out["source"] = "stockfish"
            with self.lock:
                infos = self._analyse(board, chess.engine.Limit(time=time_s), multipv=multipv)
            if isinstance(infos, dict):
                infos = [infos]
            for info in infos:
                pv = info.get("pv") or []
                if not pv:
                    continue
                mv = pv[0]
                out["top"].append({
                    "uci": mv.uci(),
                    "san": board.san(mv),
                    "pct": None,
                    "from": chess.square_name(mv.from_square),
                    "to": chess.square_name(mv.to_square),
                })
            out["note"] = out["note"] or "Maia non disponibile: previsione del motore, non di un umano"

        out["time_ms"] = int((time.time() - t0) * 1000)
        return out

    def _reply_rows(self, board_after: chess.Board, time_s: float, multipv: int = 5):
        """Risposte candidate dell'avversario con la loro valutazione (POV suo)."""
        opp = board_after.turn
        with self.lock:
            infos = self._analyse(board_after, chess.engine.Limit(time=time_s),
                                  multipv=multipv)
        if isinstance(infos, dict):
            infos = [infos]
        rows = []
        for info in infos:
            pv = info.get("pv") or []
            if not pv:
                continue
            sc = info["score"].pov(opp)
            rows.append({
                "uci": pv[0].uci(),
                "san": board_after.san(pv[0]),
                "cp": None if sc.is_mate() else sc.score(mate_score=None),
                "mate": sc.mate() if sc.is_mate() else None,
            })
        return rows

    def trap_index(self, board: chess.Board, move: chess.Move, time_s: float = 0.10,
                   maia_elo: int = 1200) -> dict:
        """0..1: quanto e' probabile che l'avversario sbagli su questa mossa,
        pesato con quanto gli costa sbagliare. Una sola analisi per mossa."""
        b = board.copy(stack=False)
        b.push(move)
        empty = {"trap": 0.0, "expected_loss": 0, "blunder_pct": 0.0, "source": None}
        if b.is_game_over():
            return empty
        rows = self._reply_rows(b, time_s)
        if not rows:
            return empty

        def val(r):
            if r["mate"] is not None:
                return 100000 if r["mate"] > 0 else -100000
            return r["cp"] if r["cp"] is not None else -100000

        best = max(val(r) for r in rows)
        probs = None
        if self.maia is not None and self.maia.ready:
            try:
                probs, _win = self.maia.move_probs(b.fen(), int(maia_elo), int(maia_elo))
            except Exception:
                probs = None

        if probs:
            weights = {r["uci"]: float(probs.get(r["uci"], 0.0)) for r in rows}
            src = "maia"
        else:
            weights = {r["uci"]: 1.0 / len(rows) for r in rows}
            src = "uniform"

        exp = 0.0
        blunder = 0.0
        for r in rows:
            loss = max(0, best - val(r))
            exp += weights[r["uci"]] * loss
            if loss >= 150:
                blunder += weights[r["uci"]]
        return {
            "trap": round(min(1.0, exp / 120.0), 3),
            "expected_loss": int(exp),
            "blunder_pct": round(100.0 * blunder, 1),
            "source": src,
        }

    def analyze(
        self,
        fen: str,
        multipv: int = 6,
        time_s: float = 1.5,
        depth: int | None = None,
        tolerance: int = 90,
        rating: int = 1200,
        mode: str = "gambit",
        shallow_depth: int = 5,
        lc0_nodes: int | None = None,
        maia: bool = False,
        human_min_pct: float = 1.0,
        maia_elo_oppo: int | None = None,
        my_color: str | None = None,
        traps: bool = True,
        trap_time: float = 0.08,
        gambit_tolerance: int = 250,
    ) -> dict:
        board = chess.Board(fen)
        turn_fixed = False
        if not board.is_valid():
            # il tratto dedotto dal DOM potrebbe essere sbagliato: prova a invertirlo
            parts = fen.split()
            parts[1] = "b" if parts[1] == "w" else "w"
            alt = chess.Board(" ".join(parts))
            if alt.is_valid():
                board, turn_fixed = alt, True
        if not board.is_valid():
            # es. re catturabile o materiale impossibile: Stockfish esce con
            # exit code 1 e si porta dietro il server. Meglio un errore chiaro.
            raise ValueError(
                "posizione non valida (re in presa o pezzi impossibili): "
                "scacchiera letta male, riprova o cambia il turno"
            )
        my_side = None
        mc = (my_color or "").strip().lower()
        if mc in ("white", "black"):
            my_side = chess.WHITE if mc == "white" else chess.BLACK
        if my_side is not None and board.turn != my_side:
            # TOCCO A LUI. Il pannello deve mostrare comunque LE MIE MOSSE, quindi:
            # prima la sua mossa piu' probabile, poi l'analisi della posizione che
            # ne risulta (dove tocca a me). Niente "fasi": sempre le stesse due cose.
            pred = self.predict(board.fen(), elo=rating, time_s=max(0.2, time_s))
            top = (pred.get("top") or [None])[0]
            if top is None:
                return {
                    "fen": board.fen(),
                    "turn": "white" if board.turn == chess.WHITE else "black",
                    "my_color": mc,
                    "phase": "opponent",
                    "turn_fixed": turn_fixed,
                    "depth": 0,
                    "time_ms": pred.get("time_ms", 0),
                    "moves": [],
                    "all": [],
                    "best": None,
                    "prediction": pred,
                    "prediction_after": None,
                    "note": pred.get("note") or "nessuna previsione disponibile",
                }
            b2 = board.copy(stack=False)
            b2.push(chess.Move.from_uci(top["uci"]))
            res = self.analyze(
                b2.fen(),
                multipv=multipv, time_s=time_s, depth=depth, tolerance=tolerance,
                rating=rating, mode=mode, shallow_depth=shallow_depth,
                lc0_nodes=lc0_nodes, maia=maia, human_min_pct=human_min_pct,
                maia_elo_oppo=maia_elo_oppo, my_color=mc, traps=traps,
                trap_time=trap_time, gambit_tolerance=gambit_tolerance,
            )
            res["phase"] = "opponent"
            # le mie mosse sono calcolate DOPO questa risposta: va detto, se no
            # sembrano mosse impossibili sulla posizione che si vede
            res["assumed_reply"] = top["san"]
            res["assumed_reply_uci"] = top["uci"]
            res["prediction"] = pred
            # stessa forma del caso "tocca a me": il client ha una sola logica
            res["prediction_after"] = {
                "top": pred["top"],
                "after": None,
                "elo": rating,
                "source": pred["source"],
                "note": pred.get("note"),
                "fen_before": board.fen(),
            }
            res["note"] = None
            return res
        t_all = time.time()      # tempo percepito: include trappole e Maia
        multipv = max(1, min(10, multipv))
        if self.kind == "lc0":
            # lc0 ragiona a nodi: il tempo da solo non basta a fermarlo bene
            limit = chess.engine.Limit(nodes=lc0_nodes or 900, time=time_s * 2.5)
            shallow_limit = chess.engine.Limit(nodes=max(8, (lc0_nodes or 900) // 20), time=0.15)
        else:
            limit = (
                chess.engine.Limit(depth=depth, time=time_s)
                if depth
                else chess.engine.Limit(time=time_s)
            )
            shallow_limit = chess.engine.Limit(depth=shallow_depth)
        with self.lock:
            infos = self._analyse(board, limit, multipv=multipv)
        if isinstance(infos, dict):
            infos = [infos]

        rows = []
        for i, info in enumerate(infos):
            pv = info.get("pv") or []
            if not pv:
                continue
            move = pv[0]
            sc = info["score"].pov(board.turn)
            mate = sc.mate() if sc.is_mate() else None
            cp = sc.score(mate_score=None) if not sc.is_mate() else None
            san = board.san(move)
            feat = move_features(board, move)
            rows.append(
                {
                    "rank_engine": i + 1,
                    "uci": move.uci(),
                    "san": san,
                    "from": chess.square_name(move.from_square),
                    "to": chess.square_name(move.to_square),
                    "cp": cp,
                    "mate": mate,
                    "depth": info.get("depth"),
                    "aggression": aggression(feat),
                    "features": feat,
                    "_move": move,
                }
            )
        if not rows:
            raise RuntimeError("il motore non ha restituito mosse")

        # --- libro dei gambetti: se la posizione e' in libro, la mossa e' quella
        book = book_move(board)
        for r in rows:
            r["book"] = book["name"] if (book and r["uci"] == book["uci"]) else None
        if book and not any(r["book"] for r in rows):
            # il motore a questa profondita' non la propone (spesso e' "peggiore"):
            # la valutiamo a parte e la mettiamo in gara come le altre.
            mv = chess.Move.from_uci(book["uci"])
            b2 = board.copy(stack=False)
            b2.push(mv)
            with self.lock:
                info = self._analyse(b2, chess.engine.Limit(time=time_s))
            sc_us = -info["score"].pov(b2.turn)
            mate = sc_us.mate() if sc_us.is_mate() else None
            cp = None if mate is not None else sc_us.score(mate_score=None)
            feat = move_features(board, mv)
            rows.append({
                "rank_engine": 99,
                "uci": book["uci"],
                "san": board.san(mv),
                "from": chess.square_name(mv.from_square),
                "to": chess.square_name(mv.to_square),
                "cp": cp,
                "mate": mate,
                "depth": info.get("depth"),
                "aggression": aggression(feat),
                "features": feat,
                "book": book["name"],
                "_move": mv,
            })

        # --- trap index: una analisi per candidata (~0.1 s l'una). Si valutano le
        # prime del motore + la mossa di libro, altrimenti una mossa non valutata
        # sembrerebbe "senza trappole" solo perche' nessuno l'ha guardata.
        opening = board.fullmove_number <= 12 and len(board.piece_map()) >= 24
        if traps:
            cand = rows[:5] + [r for r in rows[5:] if r["book"]]
            for r in cand:
                t = self.trap_index(board, chess.Move.from_uci(r["uci"]),
                                    time_s=trap_time, maia_elo=rating)
                r.update({"trap": t["trap"], "trap_loss": t["expected_loss"],
                          "trap_src": t["source"]})
        for r in rows:
            r.setdefault("trap", 0.0)
            r.setdefault("trap_loss", 0)
            r.setdefault("trap_src", None)

        # eval del migliore, POV di chi muove
        def key_cp(r):
            if r["mate"] is not None:
                return 100000 if r["mate"] > 0 else -100000
            return r["cp"] if r["cp"] is not None else -100000

        best_cp = max(key_cp(r) for r in rows)
        best_engine = max(rows, key=key_cp)
        eval_before = best_engine["cp"]

        # --- secondo passaggio: come la vede chi calcola poco ("occhio umano")
        # Due proxy: una ricerca superficiale del motore, e il puro conteggio
        # materiale (quello che vede un umano che non calcola). Il gulf e' la
        # distanza fra questo sguardo e quello profondo: e' la firma delle
        # mosse brillanti (Zaidi & Guerzhoy 2024: a 10 nodi sembrano perdenti,
        # a 100 nodi vincenti).
        with self.lock:
            for r in rows:
                b2 = board.copy(stack=False)
                move = r.pop("_move")
                b2.push(move)
                mat = material_cp(b2, board.turn)
                try:
                    si = self._analyse(b2, shallow_limit)
                    ssc = si["score"].pov(b2.turn)  # POV avversario
                    if ssc.is_mate():
                        shallow = -1200 if ssc.mate() > 0 else 1200
                    else:
                        shallow = -(ssc.score(mate_score=None) or 0)
                except Exception:
                    shallow = None
                r["material_cp"] = mat
                r["shallow_cp"] = shallow
                naive = min(mat, shallow if shallow is not None else mat)
                r["gulf"] = human_gulf(r["cp"], naive)

        threshold = sacrifice_threshold(rating)
        for r in rows:
            r["gap_from_best"] = best_cp - key_cp(r)
        tol = tolerance

        # --- Maia: "un umano di questo Elo giocherebbe questa mossa?"
        maia_info = None
        if maia and self.maia is not None:
            if self.maia.loading:
                self.maia.wait(3.0)
            if self.maia.ready:
                try:
                    maia_info = self.maia.annotate(rows, board.fen(), rating, maia_elo_oppo)
                except Exception as e:  # pragma: no cover
                    maia_info = {"error": str(e)}
            else:
                maia_info = {"error": self.maia.error or "modello in caricamento"}

        brilliant = []
        for r in rows:
            if is_brilliant(r, eval_before, threshold, tol):
                r["brilliant"] = True
                r["brilliant_score"] = brilliant_score(r, r["gulf"], eval_before)
                brilliant.append(r)
            else:
                r["brilliant"] = False
                r["brilliant_score"] = round(
                    0.7 * brilliant_score(r, r["gulf"], eval_before), 3
                )

        # --- "stile Maia aggressivo": la probabilita' umana viene pesata con la
        # propensione al sacrificio. Serve a scegliere fra le mosse che un umano
        # giocherebbe quella che un umano AGGRESSIVO giocherebbe.
        human_min = max(0.0, float(human_min_pct))
        for r in rows:
            hp = r.get("human_pct")
            if hp is None:
                r["human_aggr_pct"] = None
                r["human_ok"] = True
                continue
            aggr = hp * (1.0 + 2.5 * r["brilliant_score"])
            r["human_aggr_pct"] = round(min(100.0, aggr), 2)
            # una mossa geniale passa SEMPRE: priorita' assoluta
            r["human_ok"] = bool(r["brilliant"]) or aggr >= human_min

        # in apertura si accetta di perdere materiale: e' il prezzo del gambetto
        def admissible(r):
            slack = (gambit_tolerance if opening else tolerance) + int(
                90 * max(0.0, r["features"].get("potential_gain", 0.0))
            )
            loss = best_cp - key_cp(r)
            # un dono si propone SOLO se qualcosa lo ripaga (trappola o matto):
            # senza questo filtro uscivano pezzi regalati che non portavano a nulla
            if not pays_off(r, loss):
                return False
            if r["book"] and loss <= 500:
                return True     # un gambetto di libro passa, ma non oltre 5 pedoni
            return key_cp(r) >= best_cp - slack

        safe = [r for r in rows if admissible(r)]
        mode_note = None
        if mode == "brilliant":
            # le mosse geniali hanno priorita' assoluta: nessun filtro umano
            pool = list(brilliant)
            if not pool:
                mode_note = "nessun sacrificio valido qui: non ci sono mosse assurde da giocare"
        else:
            pool = safe
            if len(pool) < 4:
                # allarga finche' non ha almeno 4 candidate, MA senza mai
                # riammettere un dono non pagato (era la falla: il ramo di
                # allargamento scavalcava il filtro e rimetteva in vetrina
                # mosse che costavano 5 pedoni)
                for mult in (2, 3, 6):
                    pool = [r for r in rows
                            if key_cp(r) >= best_cp - tolerance * mult
                            and pays_off(r, best_cp - key_cp(r))]
                    if len(pool) >= 4:
                        break
            if not pool:
                pool = [best_engine]

        # --- stile: libro + trappola + materiale offerto.
        # La mossa migliore del motore, se e' quieta, paga una penalita': il
        # criterio e' la spettacolarita' e la probabilita' che l'altro sbagli.
        # la penalita' sulla main line ha senso solo se c'e' davvero un'alternativa
        # trappola: in una posizione piatta meglio la mossa migliore che il rumore
        has_bait = any(r["trap"] >= 0.15 or r["features"]["sacrifice"] >= 150 for r in pool)
        for r in pool:
            loss = best_cp - key_cp(r)
            sac = min(r["features"]["sacrifice"], 800) / 800.0
            kp = min(max(0.0, r["features"]["king_pressure"]), 6) / 6.0
            pot = r["features"].get("potential", 0.0)
            bookw = 1.0 if r["book"] else 0.0
            # avanti, non indietro: i rientri non sono da Tal
            adv = max(0.0, min(1.0, r["features"].get("advance", 0) / 4.0))
            if opening:
                s = (0.50 * bookw + 0.40 * r["trap"] + 0.25 * sac
                     + 0.10 * kp + 0.10 * pot + 0.06 * adv)
            else:
                s = (0.15 * bookw + 0.55 * r["trap"] + 0.30 * sac
                     + 0.20 * kp + 0.15 * pot + 0.10 * adv)
            # il costo in eval pesa sempre: un dono pagato resta un dono, e
            # non deve scavalcare una mossa migliore solo perche' e' "bella"
            s -= min(0.40, loss * 0.0015)
            r["penalty_mainline"] = bool(
                r is best_engine and not r["book"]
                and r["features"]["sacrifice"] < 150 and r["trap"] < 0.2
            )
            if r["penalty_mainline"] and has_bait:
                s -= 0.30
            r["style_score"] = round(s, 3)
        # coerenza in vetrina: prima le mosse entro un pedone dalla migliore
        # (ordinate per stile), poi le altre. Senza questo una "bella" mossa che
        # costa 125 cp scavalca quella che ne vale 125 in piu'.
        tight = [r for r in pool if best_cp - key_cp(r) <= 100]
        tight_ids = {id(r) for r in tight}
        loose = [r for r in pool if id(r) not in tight_ids]
        tight.sort(key=lambda r: (-r["style_score"], -key_cp(r)))
        loose.sort(key=lambda r: (-r["style_score"], -key_cp(r)))
        pool = tight + loose

        # la risposta piu' probabile dell'avversario alla mia prima scelta: cosi'
        # il pannello mostra sempre UNA mossa sua, anche quando tocca a me.
        prediction_after = None
        if pool:
            try:
                b_after = board.copy(stack=False)
                b_after.push(chess.Move.from_uci(pool[0]["uci"]))
                if not b_after.is_game_over():
                    prediction_after = self.predict(b_after.fen(), elo=rating,
                                                    time_s=0.2, multipv=2)
                    prediction_after["after"] = pool[0]["san"]
            except Exception:
                prediction_after = None

        for r in pool:
            r["is_best_engine"] = r is best_engine
            r["why"] = explain_move(r, best_cp - key_cp(r))
            r["tags"] = tags_for(
                r["features"],
                r["cp"],
                r["mate"],
                best_engine["cp"] if best_engine["cp"] is not None else None,
                r is best_engine,
            )
            if r["brilliant"]:
                r["tags"] = ["BRILLIANTE"] + [t for t in r["tags"] if t != "rischiosa"]
            if r.get("human_pct") is not None:
                if r["human_ok"]:
                    r["tags"].append("UMANA")
                elif not r["book"]:
                    # un gambetto di libro non e' "non umano": e' di libro
                    r["tags"].append("NON UMANA")
            r["attr"] = classify_attr(r, threshold)
            if r["book"]:
                r["tags"].append("GAMBETTO")

        return {
            "fen": board.fen(),
            "turn": "white" if board.turn == chess.WHITE else "black",
            "turn_fixed": turn_fixed,
            "phase": "me",
            "my_color": mc or None,
            "book": book,
            "opening": opening,
            "depth": max((r["depth"] or 0) for r in rows),
            "time_ms": int((time.time() - t_all) * 1000),
            "mode": mode,
            "rating": rating,
            "sacrifice_threshold": threshold,
            "eval_before": eval_before,
            "note": mode_note,
            "human_min_pct": human_min,
            "potential_now": sacrifice_potential(board, board.turn),
            "maia": {
                "requested": bool(maia),
                "ready": bool(self.maia and self.maia.ready),
                "loading": bool(self.maia and self.maia.loading),
                "error": (self.maia.error if self.maia else None),
                "info": maia_info,
            },
            "best": {
                "san": best_engine["san"],
                "uci": best_engine["uci"],
                "cp": best_engine["cp"],
                "mate": best_engine["mate"],
            },
            "moves": pool,
            "prediction_after": prediction_after,
            "brilliant_count": len(brilliant),
            "all": rows,
        }


if __name__ == "__main__":
    import json
    import sys

    te = TalEngine()
    try:
        fen = sys.argv[1] if len(sys.argv) > 1 else chess.STARTING_FEN
        print(json.dumps(te.analyze(fen), indent=2, ensure_ascii=False))
    finally:
        te.quit()
