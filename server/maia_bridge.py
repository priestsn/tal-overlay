#!/usr/bin/env python3
"""
maia_bridge.py — Maia-2 (CSSLab, Toronto): rete che predice le mosse di un
umano di un certo Elo. Serve a rispondere a una domanda sola:

    "quanto e' probabile che un umano di Elo X giochi QUESTA mossa?"

Le mosse che piacciono a Stockfish ma che Maia dà a 0.1% sono roba da motore,
non da umano: non stanno in piedi in una partita vera e non somigliano a un
sacrificio che qualcuno troverebbe davvero.

Il modello si carica in background (circa 30-60 s la prima volta, poi i pesi
sono in maia2_models/): il server non deve aspettare per partire.
"""

from __future__ import annotations

import threading
import time


class MaiaBridge:
    def __init__(self, model_type: str = "rapid", device: str = "cpu"):
        self.model_type = model_type
        self.device = device
        self.lock = threading.Lock()
        self.load_s: float | None = None
        self.error: str | None = None
        self._model = None
        self._prep = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._load, name="maia-load", daemon=True)
        self._thread.start()

    # ---------------------------------------------------------------- load
    def _load(self):
        t0 = time.time()
        try:
            from maia2 import inference, model

            self._model = model.from_pretrained(type=self.model_type, device=self.device)
            self._prep = inference.prepare()
            self.load_s = round(time.time() - t0, 1)
        except Exception as e:  # pragma: no cover - dipende dall'ambiente
            self.error = f"{type(e).__name__}: {e}"
        finally:
            self._ready.set()

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and self._model is not None

    @property
    def loading(self) -> bool:
        return not self._ready.is_set()

    def wait(self, timeout: float = 0.0) -> bool:
        return self._ready.wait(timeout) and self._model is not None

    # ------------------------------------------------------------ inference
    def move_probs(self, fen: str, elo_self: int, elo_oppo: int | None = None):
        """Ritorna ({uci: probabilita'}, win_prob_umana) per la posizione."""
        if not self.ready:
            raise RuntimeError("Maia non pronta")
        from maia2 import inference

        elo_oppo = elo_self if elo_oppo is None else elo_oppo
        with self.lock:
            moves, win = inference.inference_each(
                self._model, self._prep, fen, int(elo_self), int(elo_oppo)
            )
        return moves, win

    def annotate(self, rows: list[dict], fen: str, elo_self: int, elo_oppo: int | None = None) -> dict:
        """Aggiunge human_prob / human_rank / human_pct a ogni riga."""
        probs, win = self.move_probs(fen, elo_self, elo_oppo)
        ordered = sorted(probs.items(), key=lambda kv: -kv[1])
        rank_of = {uci: i + 1 for i, (uci, _p) in enumerate(ordered)}
        top_p = ordered[0][1] if ordered else 0.0
        for r in rows:
            p = float(probs.get(r["uci"], 0.0))
            r["human_prob"] = round(p, 5)
            r["human_pct"] = round(100.0 * p, 2)
            r["human_rank"] = rank_of.get(r["uci"])
            r["human_relative"] = round(p / top_p, 3) if top_p else 0.0
        return {
            "human_win_prob": round(float(win), 4),
            "human_top_move": ordered[0][0] if ordered else None,
            "human_top_prob": round(float(top_p), 4),
            "maia_model": self.model_type,
            "maia_elo": elo_self,
        }
