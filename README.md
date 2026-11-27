<div align="center">

<img src="docs/logo.png" width="132" alt="Tal Overlay">

# Tal Overlay

**Suggerimenti di scacchi che non assomigliano a un motore: gambetti, trappole e una spiegazione in italiano.**

Solo le tue mosse. Una sola previsione per l'avversario. Zero main line.

[![License: MIT](https://img.shields.io/badge/license-MIT-ffd54a.svg)](#licenza)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-4ad3ff.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-6ee7a0.svg)
![Engine](https://img.shields.io/badge/Stockfish%20%2B%20Maia--2-local-ff9ad5.svg)

<img src="docs/screenshot.png" width="880" alt="Pannello Tal Overlay">

</div>

---

## Cos'è

Un overlay per **[chess.com](https://www.chess.com)** che parla come un giocatore, non come un motore.

* **Solo le tue mosse.** Il pannello consiglia sempre e soltanto le mosse del giocatore — anche quando tocca all'avversario: in quel caso calcola la sua risposta più probabile e ti mostra cosa giocherai dopo.
* **Una sola riga per lui.** La mossa più probabile dell'avversario, con la percentuale, presa da **Maia-2** (rete addestrata su partite umane), non da Stockfish.
* **Stile gambetto.** Libro di 16 linee indicizzate per EPD (Re/Muzio, Evans, Danese, Halloween, Wing, Cochrane, Grob, Smith-Morra, Englund, Blackburne, Traxler, Lettone, From, Budapest, Albin, Elefante), più un *trap index* che misura quanto è probabile che l'altro sbagli e quanto gli costa.
* **Un dono solo se è pagato.** Una mossa che regala materiale passa solo se la trappola la ripaga (o se sei già nettamente avanti).
* **Il perché, in pagina.** Ogni consiglio ha una frase in italiano: cosa offri, cosa speri, quanto costa.

Niente auto-mossa: l'overlay suggerisce, il giocatore decide.

## Come funziona

```
┌──────────────────┐   FEN + my_color    ┌──────────────────────────────┐
│  content.js      │ ──────────────────► │  tal_server.py (127.0.0.1)   │
│  (overlay)       │                     │                              │
│  - legge il FEN  │ ◄────────────────── │  Stockfish  ── MultiPV       │
│    da wc-chess-  │   mosse + trap +    │  Maia-2     ── probabilità   │
│    board.game    │   previsione + why  │  trap_book  ── gambetti      │
│  - disegna SVG   │                     │  pays_off   ── filtri        │
└──────────────────┘                     └──────────────────────────────┘
```

1. **Lettura esatta, non euristica.** La board di chess.com espone il gioco: `wc-chess-board.game.getFEN()` (posizione **e** tratto) e `getPlayingAs()` (1 = bianco, 2 = nero). Niente turno indovinato dalla parità delle mosse o dagli orologi: era la fonte di tutti gli inciampi. Se i metodi mancano, si ricade sulla lettura del DOM.
2. **Flip dal gioco.** `game.getOptions().flipped` decide come ruotare le frecce: da nero non si specchia più nulla.
3. **Analisi.** Stockfish MultiPV dà le candidate; per ognuna si misura il *trap index* — una sola analisi della posizione **dopo** la mossa, lato avversario, incrociata con le probabilità umane di Maia sulle sue risposte:

   ```
   exp_loss = Σ P_umana(risposta) · cp che gli costa sbagliare
   trap     = min(1, exp_loss / 120)
   ```

4. **Selezione.** `style_score = libro + trap + materiale offerto + pressione + progresso − costo in eval`. In apertura il libro pesa 0.50 e il trap 0.40; dopo, il trap sale a 0.55. In vetrina entrano prima le mosse entro un pedone dalla migliore.
5. **Filtro anti-regalo.** `pays_off()`: fino a 150 cp si accetta (è il prezzo di un gambetto), oltre servono matto, vantaggio residuo ≥ +4 con perdita ≤ 300 cp, oppure una trappola che ripaghi almeno il 50-70% del danno.
6. **Due passaggi progressivi.** Risposta veloce (~200 ms) e approfondimento (~1.2 s) con trappole e Maia. Un watchdog indipendente da 800 ms riprende se il DOM si inchioda.

## Screenshot

| Tocca a te | Tocca a lui |
|---|---|
| ![mosse](docs/screenshot.png) | ![previsione](docs/screenshot-previsione.png) |

> Dal banco di prova integrato (`GET /demo`, scacchiera finta servita dalla stessa origine). A sinistra le tue mosse con il perché; a destra la premessa `SE GIOCA …` e la tua risposta già pronta, senza frecce su una posizione che ancora non esiste.

## Installazione

### 1. Server locale

Requisiti: **Python 3.11+**, [uv](https://docs.astral.sh/uv/), Stockfish.

```bash
git clone https://github.com/priestsn/tal-overlay.git
cd tal-overlay

# Stockfish (Windows x86-64; su Linux/macOS prendi l'asset giusto)
curl -L -o sf.zip https://github.com/official-stockfish/Stockfish/releases/latest/download/stockfish-windows-x86-64-universal.zip
unzip -q sf.zip -d engine && rm sf.zip

uv venv .venv
uv pip install --python .venv/Scripts/python.exe chess        # Linux/macOS: .venv/bin/python
```

Avvio:

```bash
.venv/Scripts/python.exe server/tal_server.py     # http://127.0.0.1:8188
```

Verifica:

```bash
curl -s http://127.0.0.1:8188/health
# {"ok": true, "engine": "stockfish", "maia": {...}, "requests": 0}
```

**Maia-2 (opzionale ma consigliato).** Serve per la previsione "umana" e per il trap index:

```bash
uv pip install --python .venv/Scripts/python.exe maia2
```

Al primo avvio scarica i pesi in `maia2_models/` (circa 10 s). Senza Maia il server funziona: la previsione arriva da Stockfish e il pannello lo dichiara (`source: "stockfish"`).

### 2. Overlay nel browser

**Estensione (consigliata)**

1. Apri `chrome://extensions`, attiva *Modalità sviluppatore*
2. *Carica estensione non pacchettizzata* → cartella `ext/`

**Userscript (Tampermonkey)**

Installa da `http://127.0.0.1:8188/tal-overlay.user.js` — è generato dalla stessa sorgente dell'estensione:

```bash
python tools/build_userscript.py
```

## Uso

1. Apri una partita o un'analisi su chess.com.
2. Il pannello parte da solo; `Alt+A` forza l'analisi, `Auto: on` la tiene aggiornata.
3. Leggi: **LE TUE MOSSE** (con il perché sotto la prima) e, in fondo, **lui gioca adesso: Nf6 32%**.
4. `⚙` apre le impostazioni: Elo per Maia, indirizzo del server, `io gioco: B/N` se il colore è letto male.

| Pulsante | Cosa fa |
|---|---|
| `Analizza` | analisi immediata della posizione |
| `Auto: on` | ri-analizza a ogni mossa |
| `Solo !!` | mostra solo i sacrifici validi |
| `Maia` | filtra con le probabilità umane |
| `io gioco: B/N` | inverte il colore (rete di sicurezza) |

## API

`POST /analyze`

```json
{
  "fen": "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4",
  "my_color": "white",
  "time": 0.4, "multipv": 4, "rating": 1200, "maia": true,
  "traps": true, "gambit_tolerance": 250, "mode": "gambit"
}
```

Risposta (estratto):

```json
{
  "phase": "me",
  "moves": [
    {"san": "b4", "cp": -11, "book": "Evans", "trap": 0.13, "trap_loss": 16,
     "style_score": 0.62, "tags": ["GAMBETTO"],
     "why": "Gambetto di libro (Evans); offro un pedone; se accetta sbaglia nel 13% dei casi e mi rende ~16 cp."}
  ],
  "prediction_after": {"after": "b4", "top": [{"san": "Bxb4", "pct": 45.0}]}
}
```

Quando tocca all'avversario il server risponde con la sua mossa prevista **e** le tue mosse calcolate dopo quella risposta (`assumed_reply`), così il pannello mostra sempre le stesse due cose.

Altri endpoint: `GET /health`, `POST /predict {fen, elo}`, `GET /demo` (banco di prova), `GET /tal-overlay.user.js`.

## Test

Tutti i test girano con l'interprete della venv, senza pytest:

```bash
.venv/Scripts/python.exe tests/test_trap_book.py     # libro legale + indice EPD
.venv/Scripts/python.exe tests/test_predict.py       # previsione umana
.venv/Scripts/python.exe tests/test_trap_score.py    # il trap discrimina
.venv/Scripts/python.exe tests/test_phase.py         # fasi + spiegazioni
.venv/Scripts/python.exe tests/test_doni.py          # mai doni non pagati
.venv/Scripts/python.exe tests/test_client_phase.py  # pannello (Chrome headless)
.venv/Scripts/python.exe tests/test_watchdog.py      # ripresa + flip
.venv/Scripts/python.exe tests/test_race.py          # mosse ravvicinate
```

## Struttura

```
server/
  tal_server.py      HTTP su 127.0.0.1:8188 (stdlib), /analyze /predict /demo
  tal_engine.py      Stockfish + Maia-2, trap index, pays_off, explain_move
  trap_book.py       16 linee di gambetto indicizzate per EPD
  maia_bridge.py     ponte verso Maia-2 (probabilità di mosse umane)
ext/                 estensione Chrome MV3 (content.js + manifest)
userscript/          build Tampermonkey generata da ext/content.js
tools/               build_userscript.py
tests/               batterie di prova (script, niente pytest)
docs/                logo, screenshot, note tecniche
```

## Limiti

* **Latenza.** L'approfondimento con trappole e Maia richiede ~1.0-1.4 s; il passaggio veloce ~200 ms.
* **Maia-2 è opzionale.** Senza, la previsione è del motore: il pannello lo scrive, non lo nasconde.
* **Il libro copre le prime mosse.** Da nero risponde a `1.e4` e `1.d4`; contro `1.c4`/`1.Nf3` resta il trap index.
* **Il DOM di chess.com cambia.** La lettura usa l'API del gioco; se sparisce, c'è il fallback sul DOM e il pulsante `io gioco`.
* **Fair play.** Le regole di chess.com vietano l'assistenza durante le partite. Questo progetto è pensato per **analisi e studio**: usarlo in partita è a tuo rischio.

## Licenza

MIT — vedi [LICENSE](LICENSE). Stockfish è GPLv3 e non è incluso: viene scaricato a parte. Maia-2 è dei suoi autori (CSSLab, University of Toronto).
