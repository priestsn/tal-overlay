// ==UserScript==
// @name         Tal Overlay — mosse brillanti su chess.com
// @namespace    kx100.tal-overlay
// @version      2.9.0
// @description  Legge la scacchiera di chess.com, analizza SOLO le mosse del giocatore (gambetti e trappole) e prevede la mossa dell'avversario con Maia-2.
// @author       kx100
// @match        https://www.chess.com/*
// @match        https://chess.com/*
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @connect      localhost
// @connect      *
// @run-at       document-idle
// @noframes
// ==/UserScript==

/* Tal Overlay - content script per chess.com
 * Legge la posizione dal DOM, chiede l'analisi al server locale (Stockfish)
 * e disegna frecce + pannello con le mosse piu' spettacolari.
 */
(() => {
  'use strict';
  if (window.__talOverlay) return;
  window.__talOverlay = true;

  // indirizzo del server: di default in locale, ma si puo' puntare al PC
  // (utile da telefono: http://100.x.y.z:8188 oppure http://192.168.1.50:8188)
  let SRV = 'http://127.0.0.1:8188';
  try {
    const saved = localStorage.getItem('tal:srv');
    if (saved && /^https?:\/\//.test(saved)) SRV = saved.replace(/\/+$/, '');
    // se manca la porta il default e' 8188: capita di digitare solo l'IP
    if (!/:\d+$/.test(SRV)) SRV += ':8188';
  } catch (e) {}
  const COLORS = ['#ffd54a', '#ff7a45', '#4ad3ff'];
  const state = {
    auto: true,
    display: null,
    turnOverride: null,
    pendingFen: null,
    myConfident: null,
    lastErrorAt: 0,
    wdError: false,
    myColor: null,
    myColorOverride: null,
    turnFixes: 0,
    result: null,
    busy: false,
    fen: null,
    error: null,
    ms: 0,
    mode: 'gambit',
    rating: 1200,
    maia: true,
    token: 0,
    via: null,
    deep: true,
  };

  /* ------------------------------------------------------------------ */
  /* lettura della scacchiera                                            */
  /* ------------------------------------------------------------------ */
  // Su alcune pagine chess.com disegna PIU' di una scacchiera (e da loggati la
  // prima nel DOM puo' essere vuota o nascosta): si sceglie quella che contiene
  // davvero i pezzi, altrimenti quella visibile piu' grande.
  let activeBoard = null;
  const boardCandidates = () =>
    [...document.querySelectorAll('wc-chess-board, chess-board, [class*="chess-board"], .board[class*="board"]')];

  function pickBoard() {
    let withPieces = null, maxP = 0, biggest = null, maxA = 0;
    for (const c of boardCandidates()) {
      const n = c.querySelectorAll('.piece').length;
      if (n > maxP) { maxP = n; withPieces = c; }
      const r = c.getBoundingClientRect();
      const a = r.width * r.height;
      if (a > maxA) { maxA = a; biggest = c; }
    }
    activeBoard = maxP >= 2 ? withPieces : biggest;
    return activeBoard;
  }

  const boardEl = () => {
    if (activeBoard && document.contains(activeBoard) && activeBoard.querySelectorAll('.piece').length >= 2) {
      return activeBoard;
    }
    return pickBoard();
  };

  // board disegnata su <canvas>: nessun pezzo nel DOM, l'unica strada e' la
  // lista mosse (o, se non c'e', la posizione iniziale dichiarata)
  const hasCanvasBoard = () => {
    const b = boardEl();
    return !!(b && b.querySelector('canvas'));
  };

  function squareOf(el) {
    const ds = el.getAttribute && el.getAttribute('data-square');
    if (ds && /^[a-h][1-8]$/.test(ds)) {
      return [ds.charCodeAt(0) - 96, parseInt(ds[1], 10)];
    }
    const cls = el.className || '';
    let m = cls.match(/square-([a-h])([1-8])/);
    if (m) return [m[1].charCodeAt(0) - 96, parseInt(m[2], 10)];
    m = cls.match(/square-([1-8])([1-8])/);          // chess.com: square-{file}{rank}
    if (m) return [parseInt(m[1], 10), parseInt(m[2], 10)];
    return null;
  }

  // Alcune versioni del renderer mettono i pezzi dentro lo shadow DOM di
  // wc-chess-board: querySelectorAll dal documento non li vede. Si raccolgono
  // tutte le radici (document + shadow root aperti) e si prova su ognuna.
  function allRoots() {
    const roots = [document];
    document.querySelectorAll('*').forEach((el) => { if (el.shadowRoot) roots.push(el.shadowRoot); });
    return roots;
  }

  function readPieces() {
    const out = [];
    const seen = new Set();
    const take = (nodes) => {
      nodes.forEach((el) => {
        const sq = squareOf(el);
        if (!sq) return;
        const cls = ' ' + (el.className || '') + ' ';
        const m = cls.match(/\s([wb])([pnbrqk])\s/);
        if (!m) return;
        const key = sq[0] + ':' + sq[1];
        if (seen.has(key)) return;          // niente doppioni fra le varie passate
        seen.add(key);
        out.push({ f: sq[0], r: sq[1], c: m[1], p: m[2] });
      });
    };
    const b = boardEl();
    if (b) {
      take(b.querySelectorAll('.piece'));
      if (out.length < 2) take(b.querySelectorAll('[class*="piece"]'));
    }
    if (out.length < 2) {
      take(document.querySelectorAll('.piece'));
      if (out.length < 2) take(document.querySelectorAll('[class*="piece"]'));
    }
    if (out.length < 2) {
      allRoots().slice(1).forEach((r) => {
        take(r.querySelectorAll('.piece'));
        if (out.length < 2) take(r.querySelectorAll('[class*="piece"]'));
      });
    }
    return out;
  }

  // fotografia compatta di com'e' fatta la scacchiera: serve a capire da
  // telefono, dove non c'e' la console, perche' i pezzi non si trovano
  function fingerprint(b) {
    if (!b) return 'board assente';
    const kids = [...b.children].slice(0, 3).map((c) => c.tagName.toLowerCase()
      + (c.className ? '.' + String(c.className).trim().split(/\s+/).slice(0, 2).join('.') : '')).join(' > ');
    let shadow = 0;
    document.querySelectorAll('*').forEach((e) => { if (e.shadowRoot) shadow++; });
    return `figli=${kids || 'vuoto'} | *piece*=${document.querySelectorAll('[class*="piece"]').length}`
      + ` | sq=${b.querySelectorAll('[class*="square"]').length}`
      + ` | canvas=${b.querySelectorAll('canvas').length} | shadow=${shadow}`;
  }

  // La scacchiera puo' essere disegnata su <canvas>: in quel caso nel DOM non
  // esiste nessun pezzo e la posizione si ricostruisce dalla lista delle mosse.
  // Il FEN lo calcola il server con python-chess (endpoint /analyze con "moves").
  const SAN_RE = /^(?:O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?$/;

  const cleanSan = (t) => (t || '').trim()
    .replace(/^\d+\.+/, '')
    .replace(/[!?]+$/, '')
    .replace(/\s+/g, '');

  function readMoves() {
    const collect = (root, into) => {
      const groups = new Map();
      root.querySelectorAll('.node, [data-ply], [class*="move"], [class*="node"]').forEach((el) => {
        if (el.children.length > 2) return;
        const t = cleanSan(el.textContent);
        if (!SAN_RE.test(t)) return;
        const p = el.parentElement;
        if (!p) return;
        if (!groups.has(p)) groups.set(p, []);
        groups.get(p).push(t);
      });
      let best = [];
      groups.forEach((arr) => { if (arr.length > best.length) best = arr; });
      if (best.length) into.push(best);
    };
    const found = [];
    collect(document, found);
    if (!found.length) allRoots().slice(1).forEach((r) => collect(r, found));
    if (found.length) {
      found.sort((a, b) => b.length - a.length);
      return found[0];
    }
    // ultima spiaggia: testi foglia che sembrano mosse, in ordine di documento
    const out = [];
    document.querySelectorAll('span, div').forEach((el) => {
      if (el.children.length) return;
      const t = cleanSan(el.textContent);
      if (SAN_RE.test(t)) out.push(t);
    });
    return out.length >= 2 ? out : [];
  }

  // Cache della lista mosse: durante i re-render di chess.com la lista sparisce
  // per qualche frame. Senza cache la chiave di posizione oscillerebbe fra
  // "mosse:..." e "startpos", la finestra di stabilita' non si chiuderebbe mai e
  // l'analisi automatica si fermerebbe dopo un paio di mosse.
  let lastMoves = [];
  let lastPath = location.pathname;

  function readMovesStable() {
    if (location.pathname !== lastPath) {      // pagina nuova: cache non valida
      lastPath = location.pathname;
      lastMoves = [];
    }
    const mv = readMoves();
    if (mv.length) { lastMoves = mv; return mv; }
    return lastMoves;
  }

  function castlingFlags(pieces) {
    const at = (f, r) => pieces.find((p) => p.f === f && p.r === r);
    const is = (pc, color, type) => pc && pc.c === color && pc.p === type;
    let s = '';
    const wk = at(5, 1), wr1 = at(1, 1), wr8 = at(8, 1);
    const bk = at(5, 8), br1 = at(1, 8), br8 = at(8, 8);
    if (is(wk, 'w', 'k')) {
      if (is(wr8, 'w', 'r')) s += 'K';
      if (is(wr1, 'w', 'r')) s += 'Q';
    }
    if (is(bk, 'b', 'k')) {
      if (is(br8, 'b', 'r')) s += 'k';
      if (is(br1, 'b', 'r')) s += 'q';
    }
    return s || '-';
  }

  const opposite = (c) => (c === 'white' ? 'black' : 'white');

  /* ------------------------------------------------------------------ */
  /* la board di chess.com espone il gioco                                */
  /* ------------------------------------------------------------------ */
  // wc-chess-board.game.getFEN() -> FEN completo (posizione E tratto)
  // wc-chess-board.game.getPlayingAs() -> 1 = bianco, 2 = nero
  // Verificato sul sito reale (/play/computer): getFEN() valido, playingAs=1.
  // Se i metodi non ci sono (pagine diverse) si torna a leggere il DOM.
  function boardGame() {
    try {
      const b = boardEl();
      return b && b.game ? b.game : null;
    } catch (e) { return null; }
  }

  const FEN_RE = /^[rnbqkpRNBQKP1-8/]+\s+[wb]\s+(?:K?Q?k?q?|-)\s+(?:[a-h][36]|-)(?:\s+\d+\s+\d+)?$/;

  function fenFromGame() {
    try {
      const g = boardGame();
      if (!g || typeof g.getFEN !== 'function') return null;
      let f = String(g.getFEN() || '').trim();
      if (!FEN_RE.test(f)) return null;
      if (!/\s\d+\s\d+$/.test(f)) f += ' 0 1';
      return f;
    } catch (e) { return null; }
  }

  // La board e' ruotata? Lo dice il gioco. Dedurlo dalle coordinate SVG era
  // sbagliato: su chess.com quelle <text> non ci sono e si finiva su "white",
  // disegnando le frecce specchiate per chi gioca nero.
  function boardFlipped() {
    try {
      const g = boardGame();
      if (g && typeof g.getOptions === 'function') {
        const o = g.getOptions();
        if (o && typeof o.flipped === 'boolean') return o.flipped;
      }
    } catch (e) {}
    const b = boardEl();
    if (b && /\bflipped\b/.test(b.className || '')) return true;
    return false;
  }

  // Il mio colore: identita', non orientamento. `flipped` dice dove sta la board,
  // non chi sono io: usarlo qui era l'errore che ti dava le mosse del bianco.
  function myColorFromGame() {
    try {
      const g = boardGame();
      if (!g || typeof g.getPlayingAs !== 'function') return null;
      const pa = g.getPlayingAs();
      if (pa === 1) return 'white';
      if (pa === 2) return 'black';
    } catch (e) {}
    return null;
  }

  // Chiave della posizione, una sola per analyze/tick/watchdog.
  function positionKey() {
    const gf = fenFromGame();
    if (gf) return 'game:' + gf;
    const pc = readPieces();
    if (pc.length >= 2) return buildFen(pc, detectTurn(detectMyColor().color));
    const mv = readMovesStable();
    if (mv.length >= 1) return 'mosse:' + mv.join(' ');
    if (hasCanvasBoard()) return 'startpos';
    return null;
  }

  // Orientamento dalla GEOMETRIA, non dall'ordine del DOM: su chess.com la prima
  // <text> delle coordinate e' quella in BASSO, e su una board ruotata vale 8.
  // Guardare ranks[0] significa dedurre il colore al contrario su una board
  // ruotata (il caso di chi gioca nero) — ed era esattamente il difetto.
  function orientation() {
    const b = boardEl();
    if (!b) return 'white';
    if (boardFlipped()) return 'black';
    if (/\bflipped\b/.test(b.className || '')) return 'black';
    const ranks = [...b.querySelectorAll('svg.coordinates text, .coordinates text, [class*="coordinate"] text')]
      .map((t) => ({ v: (t.textContent || '').trim(), r: t.getBoundingClientRect() }))
      .filter((o) => /^[1-8]$/.test(o.v) && o.r.height > 0);
    if (!ranks.length) return 'white';
    ranks.sort((a, c) => c.r.top - a.r.top);          // il rank piu' in basso per primo
    return ranks[0].v === '8' ? 'black' : 'white';    // in basso c'e' l'8 -> nero in basso
  }

  // Chi sono io. Primari i riquadri giocatore, poi gli OROLOGI guardati per
  // posizione sullo schermo (il mio sta in basso), infine l'orientamento.
  const MY_COLOR_SELECTORS = [
    ['#board-layout-player-bottom .cc-user-block-white', 'white'],
    ['#board-layout-player-bottom .cc-user-block-black', 'black'],
    ['#board-layout-player-bottom .user-block-white', 'white'],
    ['#board-layout-player-bottom .user-block-black', 'black'],
    ['.board-layout-player-bottom .user-block-white', 'white'],
    ['.board-layout-player-bottom .user-block-black', 'black'],
    ['#board-layout-player-bottom [class*="user-block-white"]', 'white'],
    ['#board-layout-player-bottom [class*="user-block-black"]', 'black'],
  ];

  const BLACK_RE = /(^|[\s-])(cc-user-block-|user-block-|clock-)?black([\s-]|$)/;
  const WHITE_RE = /(^|[\s-])(cc-user-block-|user-block-|clock-)?white([\s-]|$)/;

  function colorFromClasses(el) {
    if (!el) return null;
    const own = el.className || '';
    if (BLACK_RE.test(own)) return 'black';
    if (WHITE_RE.test(own)) return 'white';
    const par = el.closest('[class*="cc-user-block"], [class*="user-block"], [class*="clock"]');
    if (par) {
      const pc = par.className || '';
      if (BLACK_RE.test(pc)) return 'black';
      if (WHITE_RE.test(pc)) return 'white';
    }
    return null;
  }

  // Gli orologi: quello che sta piu' in basso sullo schermo e' il mio.
  function myColorFromClocks() {
    const all = [...document.querySelectorAll('[class*="clock"]')]
      .filter((el) => !el.closest('#tal-overlay-host'))
      .map((el) => ({ el, r: el.getBoundingClientRect() }))
      .filter((o) => o.r.width > 20 && o.r.height > 8);
    if (all.length < 2) return null;
    all.sort((a, b) => b.r.top - a.r.top);
    for (const o of all.slice(0, 2)) {
      const c = colorFromClasses(o.el);
      if (c) return c;
    }
    return null;
  }

  // Chi sta in basso, dedotto dai PEZZI: rank medio. Non dipende da classi,
  // coordinate o ordine del DOM, e regge anche quando il sito cambia markup.
  function colorAtBottomFromPieces() {
    const pieces = readPieces();
    if (pieces.length < 8) return null;
    let wSum = 0, wN = 0, bSum = 0, bN = 0;
    for (const p of pieces) {
      if (p.c === 'w') { wSum += p.r; wN++; } else { bSum += p.r; bN++; }
    }
    if (!wN || !bN) return null;
    const wMean = wSum / wN, bMean = bSum / bN;
    if (Math.abs(wMean - bMean) < 0.8) return null;   // troppo vicini: non decido
    const lowRanks = wMean < bMean ? 'white' : 'black';       // chi ha i rank bassi
    // con la board ruotata chi ha i rank bassi sta in ALTO sullo schermo
    return orientation() === 'black' ? opposite(lowRanks) : lowRanks;
  }

  function detectMyColor() {
    if (state.myColorOverride) return { color: state.myColorOverride, confident: true };
    const fromGame = myColorFromGame();
    if (fromGame) return { color: fromGame, confident: true };
    for (const [sel, color] of MY_COLOR_SELECTORS) {
      try { if (document.querySelector(sel)) return { color, confident: true }; } catch (e) {}
    }
    const fromClocks = myColorFromClocks();
    if (fromClocks) return { color: fromClocks, confident: true };
    const fromPieces = colorAtBottomFromPieces();
    if (fromPieces) return { color: fromPieces, confident: true };
    return { color: orientation() === 'black' ? 'black' : 'white', confident: false };
  }

  // Semimosse giocate: e' la sorgente DETERMINISTICA del tratto.
  function pliesPlayed() {
    return document.querySelectorAll(
      '.vertical-move-list .node, wc-move-list .node, [class*="move-list"] .node, .main-line-ply'
    ).length;
  }

  function activeClockWhere() {
    const ac = document.querySelector('.clock-player-turn, [class*="clock"][class*="player-turn"]');
    if (!ac) return null;
    if (ac.closest('#board-layout-player-bottom, .board-layout-bottom')) return 'bottom';
    if (ac.closest('#board-layout-player-top, .board-layout-top')) return 'top';
    return null;
  }

  // Il tratto NON si ricava piu' dal colore della scacchiera: si conta e si
  // ancora al mio colore. Se il conteggio non c'e', si guarda quale orologio
  // corre. Solo alla posizione iniziale si assume il bianco.
  function detectTurn(myColor) {
    if (state.turnOverride) return state.turnOverride;
    const n = pliesPlayed();
    if (n > 0) {
      const myTurn = (n % 2 === 0) === (myColor === 'white');
      return myTurn ? myColor : opposite(myColor);
    }
    const where = activeClockWhere();
    if (where) return where === 'bottom' ? myColor : opposite(myColor);
    return 'white';
  }

  function buildFen(pieces, turn) {
    const grid = {};
    pieces.forEach((p) => { grid[p.f + ',' + p.r] = p; });
    const rows = [];
    for (let r = 8; r >= 1; r--) {
      let row = '';
      for (let f = 1; f <= 8; f++) {
        const p = grid[f + ',' + r];
        row += p ? (p.c === 'w' ? p.p.toUpperCase() : p.p) : '0';
      }
      rows.push(row.replace(/0+/g, (m) => String(m.length)));
    }
    return `${rows.join('/')} ${turn === 'white' ? 'w' : 'b'} ${castlingFlags(pieces)} - 0 1`;
  }

  /* ------------------------------------------------------------------ */
  /* UI                                                                  */
  /* ------------------------------------------------------------------ */
  const host = document.createElement('div');
  host.id = 'tal-overlay-host';
  host.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483000;';
  document.documentElement.appendChild(host);
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = `
  <style>
    :host { all: initial; }
    * { box-sizing: border-box; font-family: -apple-system, "Segoe UI", Roboto, sans-serif; }
    #arrows { position:absolute; inset:0; width:100%; height:100%; overflow:visible; pointer-events:none; }
    #panel {
      position:absolute; top:78px; right:14px; width:286px; pointer-events:auto;
      background: rgba(18,20,26,.94); color:#e8e8ea; border:1px solid #2b303c;
      border-radius:12px; box-shadow:0 12px 40px rgba(0,0,0,.55); overflow:hidden;
      font-size:12.5px; line-height:1.35;
    }
    .hdr { display:flex; align-items:center; gap:8px; padding:10px 12px; min-height:40px;
      background:linear-gradient(90deg,#1d2130,#171a23); border-bottom:1px solid #2b303c;
      cursor:grab; touch-action:none; user-select:none; -webkit-user-select:none; }
    .hdr:active { cursor:grabbing; }
    .grip { color:#6f7788; font-size:15px; line-height:1; margin-right:-2px; }
    .logo { font-weight:800; letter-spacing:.5px; color:#ffd54a; }
    .stat { margin-left:auto; color:#8b93a7; font-size:11px; }
    .list { max-height:min(46vh,340px); overflow:auto; padding:6px; }
    .row { display:flex; align-items:center; gap:8px; padding:7px 8px; border-radius:8px;
      cursor:pointer; border:1px solid transparent; }
    .row:hover { background:#1f2431; }
    .row.top { background:#232838; border-color:#3a4256; }
    .dot { width:9px; height:9px; border-radius:50%; flex:0 0 auto; }
    .san { font-weight:700; font-size:13px; min-width:52px; }
    .ev { color:#9aa3b7; font-variant-numeric:tabular-nums; min-width:42px; text-align:right; }
    .tags { display:flex; flex-wrap:wrap; gap:4px; margin-left:auto; justify-content:flex-end; }
    .tag { font-size:9.5px; font-weight:700; letter-spacing:.4px; padding:2px 5px;
      border-radius:4px; background:#2a3140; color:#b9c2d4; white-space:nowrap; }
    .tag.sac { background:#4a2a13; color:#ffb37a; }
    .tag.gen { background:#3d3410; color:#ffd54a; }
    .tag.chk { background:#3a1c22; color:#ff8f9a; }
    .tag.mate { background:#123a26; color:#6ee7a0; }
    .bar { height:3px; border-radius:2px; background:#39405a; overflow:hidden; margin-top:4px; }
    .bar > i { display:block; height:100%; background:linear-gradient(90deg,#ffd54a,#ff7a45); }
    .ftr { display:flex; align-items:center; gap:6px; padding:8px; border-top:1px solid #2b303c; flex-wrap:wrap; }
    .ftr2 { display:flex; align-items:center; gap:6px; padding:0 8px 8px; }
    input.elo { width:58px; background:#1b2029; border:1px solid #39405a; color:#dfe3ec;
      border-radius:7px; padding:4px 6px; font-size:11.5px; text-align:center; }
    input.srv { flex:1 1 120px; min-width:100px; background:#1b2029; border:1px solid #39405a;
      color:#9aa3b7; border-radius:7px; padding:4px 6px; font-size:10.5px; }
    .star { color:#ffd54a; font-weight:800; }
    #min { background:transparent; border:1px solid transparent; color:#8b93a7; font-size:17px;
      padding:4px 8px; min-width:36px; min-height:32px; cursor:pointer; border-radius:7px; }
    #min:hover { background:#252b39; }
    #panel.collapsed .list, #panel.collapsed .ftr, #panel.collapsed .ftr2 { display:none; }
    @media (max-width: 760px) {
      #panel { top:auto; bottom:8px; right:8px; left:auto; width:min(72vw, 300px); font-size:13px; }
      #panel.collapsed { width:auto; min-width:0; }
      .san { font-size:14px; }
      .ev { font-size:12px; }
      .tag { font-size:10.5px; padding:3px 6px; }
      button { padding:10px 12px; font-size:13px; min-height:40px; }
      #cfg, #min { min-width:42px; min-height:38px; font-size:18px; padding:4px 8px; }
      .list { max-height:17vh; }
      .hdr { padding:8px 10px; min-height:46px; }
      .ftr2 { display:none; }
      #panel.show-cfg .ftr2 { display:flex; flex-wrap:wrap; }
      #panel.show-cfg .ftr2 input.srv { flex:1 1 100%; }
    }
    .hum { color:#7f8aa3; font-size:10.5px; min-width:34px; text-align:right; font-variant-numeric:tabular-nums; }
    .hum.low { color:#6b4450; }
    button { flex:0 0 auto; background:#2a3040; color:#dfe3ec; border:1px solid #39405a;
      border-radius:7px; padding:5px 8px; font-size:11.5px; font-weight:600; cursor:pointer; }
    button:hover { background:#333b4e; }
    button.on { background:#3f3312; border-color:#7a6320; color:#ffd54a; }
    .turn { margin-left:auto; cursor:pointer; color:#9aa3b7; font-size:11px; }
    .turn b { color:#e8e8ea; }
    .phase { font-size:11px; font-weight:700; letter-spacing:.3px; }
    .phase.me { color:#6ee7a0; }
    .phase.him { color:#ffb37a; }
    .tag.book { background:#3a1c2e; color:#ff9ad5; }
    .tag.trap { background:#4a2a13; color:#ffb37a; }
    .err { color:#ff8f9a; padding:8px; }
    .warn { color:#ffb37a; padding:6px 10px; font-size:11px; line-height:1.3; }
    .why { display:none; color:#9aa3b7; font-size:11px; line-height:1.35; padding:2px 10px 6px 22px; }
    .why.open { display:block; }
    .hint { color:#6f7788; padding:6px 10px 8px; font-size:11px; }
  </style>
  <svg id="arrows" xmlns="http://www.w3.org/2000/svg"></svg>
  <div id="panel">
    <div class="hdr"><span class="grip">⠿</span><span class="logo">\u265E TAL</span><span class="stat" id="stat">fermo</span><button id="cfg" title="impostazioni">⚙</button><button id="min" title="riduci/espandi">–</button></div>
    <div class="list" id="list"><div class="hint">Apri una scacchiera e premi Analizza (Alt+A).</div></div>
    <div class="ftr">
      <button id="go">Analizza</button>
      <button id="auto">Auto: off</button>
    </div>
    <div class="ftr2">
      <button id="solo" title="mostra solo i sacrifici validi, come le mosse !! di chess.com">Solo !!</button>
      <button id="maia" title="filtra con Maia-2: tiene solo i sacrifici che un umano di quell'Elo giocherebbe davvero">Maia</button>
      <button id="mycol">io gioco: B</button>
      <span style="color:#8b93a7;font-size:11px">Elo</span>
      <input class="elo" id="elo" type="number" min="400" max="2800" step="100" value="1200">
      <input class="srv" id="srv" type="text" spellcheck="false" title="indirizzo del server (es. http://192.168.1.50:8188)">
      <button id="srvsave" title="salva e riprova">ok</button>
    </div>
  </div>`;

  const $ = (id) => root.getElementById(id);
  const svg = $('arrows');
  const list = $('list');
  const stat = $('stat');

  /* ------------------------------------------------------------------ */
  /* frecce                                                              */
  /* ------------------------------------------------------------------ */
  function squareCenter(rect, file, rank, flipped) {
    const cell = Math.min(rect.width, rect.height) / 8;
    const x = flipped ? 8 - file : file - 1;
    const y = flipped ? rank - 1 : 8 - rank;
    return { x: rect.left + cell * (x + 0.5), y: rect.top + cell * (y + 0.5) };
  }

  // un colore per categoria: si legge a colpo d'occhio cosa sta proponendo
  const ATTR_COLORS = {
    geniale: '#2f7bff',       // blu: sacrificio validissimo, priorita' assoluta
    matto: '#2ecc71',         // verde: matto
    attacco: '#ff3b30',       // rosso: attacco al re
    sacrificio: '#b06bff',    // viola: sacrificio non geniale
    potenziale: '#22c1c3',    // turchese: posizione che prepara il sacrificio
    semplifica: '#8b93a7',    // grigio: scambio che semplifica
    solida: '#ffd54a',        // giallo: mossa normale
  };
  const attrColor = (m) => ATTR_COLORS[m.attr] || ATTR_COLORS.solida;

  /* quanto e' "forte" la mossa rispetto alle candidate mostrate */
  function moveStrength(m, all) {
    const val = (x) => (x.mate != null ? 100000 : (x.cp == null ? 0 : x.cp));
    if (m.mate != null) return 1;
    const vals = all.map(val);
    const mx = Math.max(...vals);
    const mn = Math.min(...vals);
    if (mx === mn) return 1;
    return 0.5 + 0.5 * (val(m) - mn) / (mx - mn);
  }

  /* il pannello mostra la prima scelta e al massimo altre due, in ordine di
     stile (trappola/gambetto), non in ordine di motore */
  function pickDisplay(res) {
    const moves = (res && res.moves) || [];
    return moves.slice(0, 3).map((m, i) => ({
      m,
      first: i === 0,
      color: attrColor(m),
      strength: i === 0 ? 1 : moveStrength(m, moves),
      dash: false,
    }));
  }

  function drawArrows(items) {
    svg.innerHTML = '';
    const b = boardEl();
    if (!b) return;
    const rect = b.getBoundingClientRect();
    if (rect.width < 100) return;
    const flipped = boardFlipped();
    const cell = Math.min(rect.width, rect.height) / 8;

    // la prima scelta si disegna per ultima: sta sopra alle altre
    const ordered = items.slice().sort((a, b2) => (a.first ? 1 : 0) - (b2.first ? 1 : 0));

    ordered.forEach((item) => {
      const m = item.m;
      const f1 = m.from.charCodeAt(0) - 96, r1 = parseInt(m.from[1], 10);
      const f2 = m.to.charCodeAt(0) - 96, r2 = parseInt(m.to[1], 10);
      const a = squareCenter(rect, f1, r1, flipped);
      const z = squareCenter(rect, f2, r2, flipped);
      const dx = z.x - a.x, dy = z.y - a.y;
      const len = Math.hypot(dx, dy) || 1;
      const ux = dx / len, uy = dy / len;
      const head = Math.max(10, cell * (item.first ? 0.40 : 0.30));
      const width = item.first
        ? cell * 0.20
        : cell * (0.09 + 0.09 * item.strength);
      const sx = a.x + ux * cell * 0.18, sy = a.y + uy * cell * 0.18;
      const bx = z.x - ux * head, by = z.y - uy * head;
      const color = item.color;
      const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      g.setAttribute('opacity', item.first ? '1' : String(0.55 + 0.4 * item.strength));
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      line.setAttribute('x1', sx); line.setAttribute('y1', sy);
      line.setAttribute('x2', bx); line.setAttribute('y2', by);
      line.setAttribute('stroke', color);
      line.setAttribute('stroke-width', Math.max(3, width));
      line.setAttribute('stroke-linecap', 'round');
      if (item.dash) {
        line.setAttribute('stroke-dasharray', `${Math.round(head * 0.7)} ${Math.round(head * 0.5)}`);
      }
      const tri = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
      const px = -uy, py = ux;
      tri.setAttribute('points',
        `${bx + ux * head},${by + uy * head} ` +
        `${bx + px * head * 0.62},${by + py * head * 0.62} ` +
        `${bx - px * head * 0.62},${by - py * head * 0.62}`);
      tri.setAttribute('fill', color);
      g.appendChild(line); g.appendChild(tri);
      svg.appendChild(g);
    });
  }

  /* ------------------------------------------------------------------ */
  /* pannello                                                            */
  /* ------------------------------------------------------------------ */
  function fmtEval(m) {
    if (m.mate !== null && m.mate !== undefined) return (m.mate > 0 ? '+' : '') + 'M' + Math.abs(m.mate);
    if (m.cp === null || m.cp === undefined) return '?';
    const v = m.cp / 100;
    return (v > 0 ? '+' : '') + v.toFixed(2);
  }

  function tagClass(t) {
    if (/GENIALE/.test(t)) return 'gen';
    if (/MATTO/.test(t)) return 'mate';
    if (/DONO|SACRIFICIO/.test(t)) return 'sac';
    if (/SCACCO|RE SCOPINATO/.test(t)) return 'chk';
    return '';
  }

  function syncMyColorLabel() {
    const me = state.myColorOverride || state.myColor || detectMyColor().color;
    const btn = $('mycol');
    if (btn) btn.textContent = 'io gioco: ' + (me === 'white' ? 'B' : 'N');
  }

  function render() {
    const r = state.result;
    syncMyColorLabel();

    if (state.error) {
      list.innerHTML = `<div class="err">${state.error}</div>`;
      stat.textContent = 'errore';
      svg.innerHTML = '';
      return;
    }
    if (!r) return;

    let stxt = `d${r.depth} · ${r.time_ms}ms`;
    if (state.plies != null) stxt += ` · m${state.plies}`;
    if (state.fast) stxt += ' · veloce';
    if (state.turnFixes >= 2) stxt += ' · tratto incerto';
    if (r.maia && r.maia.requested) {
      if (r.maia.ready) stxt += ' · maia';
      else if (r.maia.loading) stxt += ' · maia in carico';
      else if (r.maia.error) stxt += ' · maia ko';
    }
    stat.textContent = stxt;
    list.innerHTML = '';
    if (state.myConfident === false) {
      const w = document.createElement('div');
      w.className = 'warn';
      w.textContent = 'Non capisco di che colore giochi: apri \u2699 e premi \u00abio gioco\u00bb.';
      list.appendChild(w);
    }

    // SEMPRE le stesse due cose, qualunque sia il turno: prima le MIE mosse,
    // poi una sola riga con la mossa piu' probabile dell'avversario. Il server
    // calcola le mie mosse anche quando tocca a lui (dopo la sua mossa prevista).
    if (!r.moves.length) {
      list.innerHTML = `<div class="hint">${r.note || 'nessuna mossa da mostrare'}</div>`;
      svg.innerHTML = '';
      return;
    }
    const display = pickDisplay(r);
    state.display = display;
    const assumed = r.assumed_reply || null;
    const mineHead = document.createElement('div');
    mineHead.className = 'hint';
    // se le mosse sono calcolate dopo la SUA risposta prevista, la premessa va
    // scritta: senza, sembrano mosse che sulla scacchiera non esistono
    mineHead.textContent = assumed
      ? `SE GIOCA ${assumed}, TU GIOCHI`
      : 'LE TUE MOSSE';
    list.appendChild(mineHead);
    display.forEach((item, i) => {
      const m = item.m;
      const row = document.createElement('div');
      row.className = 'row' + (i === 0 ? ' top' : '');
      const book = m.book ? `<span class="tag book">${m.book}</span>` : '';
      // i cp valgono piu' della probabilita': "97%" su un guadagno di 80 cp
      // faceva sembrare una trappola quello che era un regalo
      const trap = m.trap >= 0.25
        ? `<span class="tag trap">TRAPPOLA +${Math.round(m.trap_loss || 0)} cp</span>`
        : '';
      row.innerHTML =
        `<span class="dot" style="background:${item.color}"></span>` +
        `<span class="san">${m.brilliant ? '<span class="star">!!</span> ' : ''}${m.san}</span>` +
        `<span class="ev">${fmtEval(m)}</span>` +
        (m.human_pct != null
          ? `<span class="hum${m.human_ok ? '' : ' low'}" title="probabilita' che un umano di ${r.rating} giochi questa mossa (Maia-2)">U ${m.human_pct > 9 ? Math.round(m.human_pct) : m.human_pct.toFixed(1)}%</span>`
          : '') +
        `<span class="tags">${book}${trap}${m.tags.map((t) => `<span class="tag ${tagClass(t)}">${t}</span>`).join('')}</span>`;
      const bar = document.createElement('div');
      bar.className = 'bar';
      bar.innerHTML = `<i style="width:${Math.round((i === 0 ? 1 : item.strength) * 100)}%"></i>`;
      const wrap = document.createElement('div');
      wrap.appendChild(row);
      wrap.appendChild(bar);
      // il perche' sta IN PAGINA, non in un tooltip: aperto per la prima mossa,
      // un clic sulla riga lo apre per le altre
      if (m.why) {
        const why = document.createElement('div');
        why.className = 'why' + (i === 0 ? ' open' : '');
        why.textContent = m.why;
        row.addEventListener('click', () => why.classList.toggle('open'));
        wrap.appendChild(why);
      }
      list.appendChild(wrap);
    });
    const pa = r.prediction_after;
    if (pa && pa.top && pa.top[0]) {
      const t0p = pa.top[0];
      const line = document.createElement('div');
      line.className = 'hint';
      const pctTxt = t0p.pct == null ? '' : ' ' + Math.round(t0p.pct) + '%';
      line.textContent = pa.after
        ? 'dopo ' + pa.after + ': lui gioca ' + t0p.san + pctTxt
        : 'lui gioca adesso: ' + t0p.san + pctTxt;
      list.appendChild(line);
    }
    // frecce solo se le mosse sono giocabili ADESSO: su una posizione ipotetica
    // (dopo la sua risposta) disegnarle sopra la scacchiera reale confonde
    if (assumed) {
      state.display = null;
      svg.innerHTML = '';
    } else {
      drawArrows(display);
    }
  }

  /* ------------------------------------------------------------------ */
  /* trasporto verso il server locale                                    */
  /* ------------------------------------------------------------------ */
  let extBroken = false;   // il ramo chrome.runtime ha già fallito: non riprovare

  const withTimeout = (p, ms, label) => Promise.race([
    p,
    new Promise((_, rej) => setTimeout(() => rej(new Error('timeout ' + label)), ms)),
  ]);

  function gmRequest(body) {
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method: 'POST',
        url: SRV + '/analyze',
        headers: { 'Content-Type': 'application/json' },
        data: JSON.stringify(body),
        timeout: 8000,
        onload: (r) => {
          let d = null;
          try {
            d = JSON.parse(r.responseText);
          } catch (e) {
            d = { error: 'risposta non JSON dal server' };
          }
          if (r.status >= 200 && r.status < 300) resolve(d);
          else reject(new Error(d.error || 'HTTP ' + r.status));
        },
        onerror: () => reject(new Error('server locale irraggiungibile')),
        ontimeout: () => reject(new Error('timeout del server locale')),
        onabort: () => reject(new Error('richiesta annullata')),
      });
    });
  }

  async function apiAnalyze(body) {
    const why = [];
    // 1) userscript/Tampermonkey: GM_xmlhttpRequest e' la via nativa, e va
    //    provata per prima. Il ramo chrome.runtime esiste in Firefox anche nei
    //    userscript, ma senza un service worker che risponda la promise resta
    //    appesa per sempre: e' il motivo per cui l'analisi "si fermava".
    if (typeof GM_xmlhttpRequest === 'function') {
      try {
        const d = await gmRequest(body);
        state.via = 'gm';
        return d;
      } catch (e) {
        why.push('gm: ' + (e && e.message ? e.message : e));
      }
    }
    // 2) estensione MV3: passa dal service worker, con timeout stretto.
    //    Se una volta non risponde non ci si riprova: rifare 6 s di attesa per
    //    ogni analisi (passaggio veloce + approfondito) triplicherebbe la latenza.
    if (!extBroken && typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.sendMessage) {
      try {
        const resp = await withTimeout(
          chrome.runtime.sendMessage({ type: 'tal:analyze', body }), 6000, 'estensione'
        );
        if (resp) {
          if (!resp.ok) throw new Error((resp.data && resp.data.error) || resp.error || 'errore server');
          state.via = 'ext';
          return resp.data;
        }
        why.push('estensione: nessuna risposta');
      } catch (e) {
        extBroken = true;
        why.push('estensione: ' + (e && e.message ? e.message : e));
      }
    }
    // 3) ultimo tentativo: fetch diretto, con abort
    try {
      const ctrl = new AbortController();
      const to = setTimeout(() => ctrl.abort(), 8000);
      const r = await fetch(SRV + '/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      clearTimeout(to);
      const d = await r.json();
      if (!r.ok) throw new Error((d && d.error) || 'errore server');
      state.via = 'fetch';
      return d;
    } catch (e) {
      why.push('fetch: ' + (e && e.message ? e.message : e));
    }
    throw new Error('nessuna via funzionante — ' + why.join(' | '));
  }

  /* ------------------------------------------------------------------ */
  /* analisi                                                             */
  /* ------------------------------------------------------------------ */
  // stato interno in sola lettura: serve a diagnosticare senza console
  window.__talDebug = () => ({
    myColor: state.myColor,
    myConfident: state.myConfident,
    myColorOverride: state.myColorOverride,
    turn: detectTurn(state.myColor || 'white'),
    plies: state.plies,
    flipped: boardFlipped(),
    fen: state.fen,
    pendingFen: state.pendingFen,
    busy: state.busy,
    auto: state.auto,
    lastError: window.__talLastError || null,
  });

  /* quello che l'ultima risposta ha detto: lo leggono i test harness */
  function rememberLast(data) {
    window.__talLastData = {
      phase: data && data.phase,
      firstSan: data && data.moves && data.moves[0] ? data.moves[0].san : null,
      predTop: data && data.prediction && data.prediction.top
        ? data.prediction.top[0].san : null,
      assumed: (data && data.assumed_reply) || null,
    };
  }

  async function analyze() {
    const my = detectMyColor();
    state.myColor = my.color;
    state.myConfident = my.confident;
    const gameFen = fenFromGame();
    // se il gioco ci da' il FEN, il tratto e' dentro: nessun indovinello
    const turn = gameFen
      ? (gameFen.split(' ')[1] === 'w' ? 'white' : 'black')
      : detectTurn(my.color);
    state.plies = pliesPlayed();
    syncMyColorLabel();
    const pieces = readPieces();
    let moves = pieces.length < 2 ? readMovesStable() : null;
    let assumedStart = false;
    if (!gameFen && pieces.length < 2 && (!moves || moves.length < 1)) {
      const b = boardEl();
      // Scacchiera su canvas (nessun pezzo leggibile) e lista mosse assente:
      // se c'e' comunque una board, l'ipotesi ragionevole e' che la partita non
      // sia ancora iniziata -> si analizza la posizione iniziale, dichiarandolo.
      if (b) {
        assumedStart = true;
        moves = [];
      } else {
        const dbg = `board=assente, pezzi=${pieces.length}, `
          + `doc=${document.querySelectorAll('.piece').length}, `
          + `boards=${document.querySelectorAll('wc-chess-board, chess-board').length}, `
          + `mosse=0, pag=${location.pathname}`;
        state.error = `Scacchiera non trovata (${dbg}) — ${fingerprint(b)}. Apri una partita o la schermata bots, poi tocca Analizza.`;
        render();
        return;
      }
    }
    const START_FEN = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';
    const fen = gameFen
      ? 'game:' + gameFen
      : assumedStart
        ? 'startpos'
        : (moves && moves.length ? 'mosse:' + moves.join(' ') : buildFen(pieces, turn));
    if (state.busy && state.pendingFen === fen) return;   // gia' in corso per QUESTA posizione
    state.pendingFen = fen;
    const token = ++state.token;
    state.busy = true;
    state.error = null;
    // rete di sicurezza: se una richiesta si impianta, non bloccare per sempre
    // l'analisi automatica (state.busy resterebbe true e stop a ogni analisi)
    const myToken = token;
    setTimeout(() => { if (state.busy && state.token === myToken) { state.busy = false; state.pendingFen = null; } }, 20000);
    if (state.fen !== fen) {
      // posizione nuova: il risultato precedente non vale piu'. Si svuota suBITO,
      // altrimenti per un secondo e mezzo il pannello mostra le mosse di prima.
      state.result = null;
      state.display = null;
      list.innerHTML = '<div class="hint">analisi…</div>';
      svg.innerHTML = '';
    }
    stat.textContent = 'analisi...';
    try {
      const base = {
        ...(gameFen ? { fen: gameFen }
          : assumedStart ? { fen: START_FEN }
          : (moves && moves.length ? { moves } : { fen })),
        my_color: my.color,
        multipv: 4,
        shallow_depth: 4,
        tolerance: 90,
        gambit_tolerance: 250,
        rating: state.rating,
        mode: state.mode,
        maia: state.maia,
        human_min_pct: 1.0,
        traps: true,
      };
      window.__talLastBody = base;   // usato dai test harness
      // 1) risposta immediata (~130 ms): frecce subito sullo schermo
      const t0 = performance.now();
      let data = await apiAnalyze({ ...base, time: 0.08, multipv: 3, traps: false });
      window.__talT = window.__talT || {};
      window.__talT.fast = performance.now();
      window.__talT.fastMs = Math.round(window.__talT.fast - (window.__talT.mutation || t0));
      if (token !== state.token) return;
      state.fen = fen;
      state.result = data;
      state.fast = true;
      // se il server ha dovuto correggere il tratto, la deduzione locale e'
      // sbagliata: si conta e si chiede, MAI si adotta il valore del server
      // (resterebbe valido sulla posizione successiva: era il ping-pong nero/bianco)
      if (data && data.turn_fixed) state.turnFixes = (state.turnFixes || 0) + 1;
      rememberLast(data);
      render();
      if (assumedStart) stat.textContent = 'iniziale (canvas, nessuna mossa leggibile)';
      else if (moves && moves.length) stat.textContent = stat.textContent + ' · m' + moves.length;
      if (state.via) stat.textContent += ' · ' + state.via;
      // 2) approfondimento: stessa posizione, ranking piu' affidabile
      if (state.deep) {
        data = await apiAnalyze({ ...base, time: 0.4 });
        window.__talT = window.__talT || {};
        window.__talT.deepMs = Math.round(performance.now() - (window.__talT.mutation || t0));
        if (token !== state.token) return;
        state.result = data;
        state.fast = false;
        rememberLast(data);
        render();
        if (assumedStart) stat.textContent = 'iniziale (canvas, nessuna mossa leggibile)';
        else if (moves && moves.length) stat.textContent = stat.textContent + ' · m' + moves.length;
        if (state.via) stat.textContent += ' · ' + state.via;
      }
      state.error = null;
    } catch (e) {
      state.lastErrorAt = Date.now();
      window.__talLastError = String(e && (e.message || e));
      state.error = /Failed to fetch|NetworkError|worker non raggiungibile|receiving end|irraggiungibile|timeout|error/i.test(
        window.__talLastError
      )
        ? 'Server locale spento: lancia start-talbots.bat e ricarica la pagina.'
        : window.__talLastError;
    } finally {
      // solo la richiesta piu' recente chiude lo stato: una risposta vecchia che
      // arriva dopo non deve sbloccare/riaprire l'analisi di una posizione nuova
      if (state.token === myToken) {
        state.busy = false;
        state.pendingFen = null;
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* eventi                                                              */
  /* ------------------------------------------------------------------ */
  const panelEl = root.querySelector('#panel');
  const setCollapsed = (v) => {
    panelEl.classList.toggle('collapsed', v);
    try { localStorage.setItem('tal:collapsed', v ? '1' : '0'); } catch (e) {}
  };
  $('min').addEventListener('click', (ev) => {
    ev.stopPropagation();
    setCollapsed(!panelEl.classList.contains('collapsed'));
  });
  const cfgBtn = $('cfg');
  if (cfgBtn) {
    cfgBtn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      panelEl.classList.toggle('show-cfg');
    });
  }
  try {
    const saved = localStorage.getItem('tal:collapsed');
    if (saved === '1' || (saved === null && window.innerWidth < 760)) {
      panelEl.classList.add('collapsed');
    }
  } catch (e) {}
  panelEl.querySelector('.hdr').addEventListener('dblclick', () => {
    setCollapsed(!panelEl.classList.contains('collapsed'));
  });

  $('go').addEventListener('click', analyze);

  $('solo').addEventListener('click', () => {
    state.mode = state.mode === 'brilliant' ? 'spettacolo' : 'brilliant';
    $('solo').classList.toggle('on', state.mode === 'brilliant');
    try { localStorage.setItem('tal:mode', state.mode); } catch (e) {}
    analyze();
  });

  $('maia').addEventListener('click', () => {
    state.maia = !state.maia;
    $('maia').classList.toggle('on', state.maia);
    try { localStorage.setItem('tal:maia', state.maia ? '1' : '0'); } catch (e) {}
    analyze();
  });

  const srvInput = $('srv');
  if (srvInput) srvInput.value = SRV;
  $('srvsave').addEventListener('click', () => {
    let v = (srvInput.value || '').trim().replace(/\/+$/, '');
    if (!/^https?:\/\//.test(v)) {
      stat.textContent = 'URL non valido';
      return;
    }
    if (!/:\d+$/.test(v)) v += ':8188';   // porta dimenticata: 8188 e' il default
    srvInput.value = v;
    SRV = v;
    try { localStorage.setItem('tal:srv', v); } catch (e) {}
    state.fen = null;
    analyze();
  });

  const eloInput = $('elo');
  try {
    const savedMode = localStorage.getItem('tal:mode');
    if (savedMode === 'brilliant') {
      state.mode = 'brilliant';
      $('solo').classList.add('on');
    }
    if (localStorage.getItem('tal:maia') === '1') {
      state.maia = true;
      $('maia').classList.add('on');
    }
    const savedElo = parseInt(localStorage.getItem('tal:elo') || '', 10);
    if (savedElo >= 400 && savedElo <= 2800) state.rating = savedElo;
    eloInput.value = state.rating;
    // colore scelto a mano: vale solo per la pagina (partita) in cui e' stato scelto
    try {
      const rawMe = localStorage.getItem('tal:mycolor');
      if (rawMe) {
        const o = JSON.parse(rawMe);
        if (o && o.page === location.pathname && (o.color === 'white' || o.color === 'black')) {
          state.myColorOverride = o.color;
        }
      }
    } catch (e) {}
  } catch (e) {}
  eloInput.addEventListener('change', () => {
    const v = Math.max(400, Math.min(2800, parseInt(eloInput.value, 10) || 1200));
    eloInput.value = v;
    state.rating = v;
    try { localStorage.setItem('tal:elo', String(v)); } catch (e) {}
    if (state.result) analyze();
  });

  $('auto').textContent = 'Auto: ' + (state.auto ? 'on' : 'off');
  $('auto').classList.toggle('on', state.auto);

  $('auto').addEventListener('click', () => {
    state.auto = !state.auto;
    $('auto').textContent = 'Auto: ' + (state.auto ? 'on' : 'off');
    $('auto').classList.toggle('on', state.auto);
    if (state.auto) analyze();
  });

  $('mycol').addEventListener('click', () => {
    const cur = state.myColorOverride || detectMyColor().color;
    state.myColorOverride = opposite(cur);
    state.turnOverride = null;
    // vale per questa pagina (questa partita), non per sempre
    try {
      localStorage.setItem('tal:mycolor', JSON.stringify({
        page: location.pathname, color: state.myColorOverride,
      }));
    } catch (e) {}
    analyze();
  });

  document.addEventListener('keydown', (e) => {
    if (e.altKey && (e.key === 'a' || e.key === 'A')) {
      e.preventDefault();
      analyze();
    }
  });

  // Il DOM di chess.com cambia per un sacco di motivi (orologi, chat, animazioni).
  // Invece di aspettare un tempo fisso, aspettiamo che il FEN resti STABILE
  // per ~60 ms: l'animazione dei pezzi dura ~180 ms, cosi' le frecce arrivano
  // subito dopo, senza analizzare una scacchiera a meta' strada.
  let poll = null;
  let lastFen = null;
  let stableSince = 0;
  const STOP_IF_STABLE_MS = 35;

  const tick = () => {
    // chiave della posizione: i pezzi se ci sono (scacchiera DOM), altrimenti
    // la lista delle mosse (scacchiera su canvas)
    const key = positionKey();
    if (!key) { clearInterval(poll); poll = null; return; }   // ci pensa il watchdog
    if (key !== lastFen) {
      lastFen = key;
      stableSince = Date.now();
      return;
    }
    if (Date.now() - stableSince < STOP_IF_STABLE_MS) return;
    clearInterval(poll);
    poll = null;
    if (key !== state.fen) analyze();
  };

  const schedule = () => {
    if (!state.auto || poll) return;
    window.__talT = window.__talT || {};
    window.__talT.mutation = performance.now();
    poll = setInterval(tick, 25);
  };
  new MutationObserver(schedule).observe(document.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['class'],
  });

  /* ------------------------------------------------------------------ */
  /* watchdog                                                            */
  /* ------------------------------------------------------------------ */
  // Non dipende ne' dal poll ne' dal MutationObserver: se qualcosa si inchioda
  // (board rimontata, observer muto, animazione che non finisce) qui si riparte
  // entro un secondo. Se non vede la scacchiera lo SCRIVE nel pannello: e' la
  // diagnosi che si puo' leggere senza console.
  let wdMiss = 0;
  setInterval(() => {
    if (!state.auto) return;
    const key = positionKey();
    if (!key) {
      wdMiss++;
      if (poll) { clearInterval(poll); poll = null; }
      if (wdMiss === 4 && !state.error) {
        state.wdError = true;
        state.error = 'Non vedo la scacchiera (' + fingerprint(boardEl()) + ') — ricarica la pagina.';
        render();
      }
      return;
    }
    wdMiss = 0;
    if (state.wdError) { state.wdError = false; state.error = null; }
    // backoff: se il server ha appena fallito non martellare
    if (state.lastErrorAt && Date.now() - state.lastErrorAt < 4000) return;
    if (key !== state.fen && key !== state.pendingFen) analyze();
  }, 800);

  /* pannello trascinabile (posizione ricordata) */
  const panel = root.getElementById ? root.getElementById('panel') : root.querySelector('#panel');
  const hdr = panel.querySelector('.hdr');
  const savePos = (l, t) => {
    try {
      localStorage.setItem('tal:pos', JSON.stringify({ l, t }));
    } catch (e) {}
  };
  try {
    const p = JSON.parse(localStorage.getItem('tal:pos') || 'null');
    if (p) {
      panel.style.left = p.l + 'px';
      panel.style.top = p.t + 'px';
      panel.style.right = 'auto';
    }
  } catch (e) {}
  hdr.style.cursor = 'grab';
  hdr.addEventListener('pointerdown', (ev) => {
    if (ev.target && ev.target.closest && ev.target.closest('button')) return; // i pulsanti restano cliccabili
    ev.preventDefault();
    const r0 = panel.getBoundingClientRect();
    const dx = ev.clientX - r0.left;
    const dy = ev.clientY - r0.top;
    // si passa subito a left/top assoluti: su mobile il pannello nasce ancorato
    // a bottom/right e senza questo salto il trascinamento "scatta"
    panel.style.left = r0.left + 'px';
    panel.style.top = r0.top + 'px';
    panel.style.right = 'auto';
    panel.style.bottom = 'auto';
    hdr.style.cursor = 'grabbing';
    try { hdr.setPointerCapture(ev.pointerId); } catch (e) {}
    const move = (e) => {
      const rr = panel.getBoundingClientRect();
      const l = Math.max(0, Math.min(window.innerWidth - rr.width, e.clientX - dx));
      const t = Math.max(0, Math.min(window.innerHeight - rr.height, e.clientY - dy));
      panel.style.left = l + 'px';
      panel.style.top = t + 'px';
    };
    const up = () => {
      hdr.style.cursor = 'grab';
      window.removeEventListener('pointermove', move, true);
      window.removeEventListener('pointerup', up, true);
      window.removeEventListener('pointercancel', up, true);
      const rr = panel.getBoundingClientRect();
      savePos(Math.round(rr.left), Math.round(rr.top));
    };
    window.addEventListener('pointermove', move, true);
    window.addEventListener('pointerup', up, true);
    window.addEventListener('pointercancel', up, true);
  });

  const redraw = () => {
    if (state.display) drawArrows(state.display);
  };
  window.addEventListener('resize', redraw);
  window.addEventListener('scroll', redraw, true);

  // primo giro automatico appena la scacchiera e' disegnata. Da telefono la
  // pagina puo' caricarsi lentamente e non esiste Alt+A: si aspetta fino a 3
  // minuti invece di arrendersi dopo 6 secondi.
  let bootTries = 0;
  const boot = setInterval(() => {
    bootTries++;
    if (readPieces().length >= 2 || readMovesStable().length >= 1 || hasCanvasBoard()) {
      clearInterval(boot);
      analyze();
    } else if (bootTries > 360) {
      clearInterval(boot);
    }
  }, 500);

  console.log('[Tal Overlay] attivo (auto: ' + state.auto + ')');
})();
