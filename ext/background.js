/* Service worker: unico punto che parla col server locale.
 * Farlo dal content script viene bloccato dal Private Network Access di Chrome
 * (pagina pubblica https -> 127.0.0.1), dal worker no: e' l'origine
 * dell'estensione, che ha host_permissions su 127.0.0.1.
 */
const SRV = 'http://127.0.0.1:8188';

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (!msg || msg.type !== 'tal:analyze') return;
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 20000);
  fetch(SRV + '/analyze', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(msg.body || {}),
    signal: ctl.signal,
  })
    .then(async (r) => {
      let data = null;
      try {
        data = await r.json();
      } catch (e) {
        data = { error: 'risposta non JSON dal server' };
      }
      sendResponse({ ok: r.ok, status: r.status, data });
    })
    .catch((e) => {
      sendResponse({ ok: false, error: String(e && e.message ? e.message : e) });
    })
    .finally(() => clearTimeout(timer));
  return true; // risposta asincrona
});
