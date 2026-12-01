// REST + events helpers shared by every view.
export const store = {
  get name() { return localStorage.getItem('pa.name') || ''; },
  set name(v) { localStorage.setItem('pa.name', v); },
  get pin() { return localStorage.getItem('pa.pin') || ''; },
  set pin(v) { localStorage.setItem('pa.pin', v); },
};

export async function api(path, { method = 'GET', body, raw } = {}) {
  const headers = {};
  if (store.pin) headers['X-PA-PIN'] = store.pin;
  let payload;
  if (raw) payload = raw;
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  const r = await fetch(path, { method, headers, body: payload });
  const data = r.headers.get('content-type')?.includes('json') ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || r.statusText);
  return data;
}

export function toast(msg, ms = 2500) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.remove('hidden');
  clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add('hidden'), ms);
}

export const $ = (s, el = document) => el.querySelector(s);
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const fmtDur = s => !s ? '' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;

// Live state push with auto-reconnect.
export function connectEvents(onMsg) {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  let ws;
  const open = () => {
    ws = new WebSocket(`${proto}://${location.host}/ws/events`);
    ws.onmessage = e => onMsg(JSON.parse(e.data));
    ws.onclose = () => setTimeout(open, 2000);
  };
  open();
}
