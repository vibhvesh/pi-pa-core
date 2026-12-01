// Output tab: pick speaker (Auto/USB/Bluetooth/jack/HDMI), Bluetooth scan/pair, admin PIN.
import { $, api, esc, store, toast } from './api.js';

const ICON = { usb: '🔌', bluetooth: '🔵', jack: '🎧', hdmi: '🖥️', other: '🔈' };

export function renderOutputs(o) {
  const cur = o.current;
  $('#outBadge').textContent = cur ? `${ICON[cur.kind]} ${cur.kind === 'jack' ? '3.5mm' : cur.kind.toUpperCase()}` : '🔇 no output';
  $('#outBadge').className = 'badge ' + (cur ? 'on' : 'off');
  const pref = o.preference;
  const row = (val, label, sub, active) => `<li><label class="t" style="display:flex;gap:10px;align-items:center">
    <input type="radio" name="out" value="${esc(val)}" ${pref === val ? 'checked' : ''} class="admin-only sel">
    <div><b>${label}${active ? ' <span class="pill on">playing</span>' : ''}</b><small>${esc(sub)}</small></div></label></li>`;
  $('#sinks').innerHTML = row('auto', '✨ Auto', cur ? `now: ${cur.label}` : 'nothing detected', false) +
    o.sinks.map(s => row(s.name, `${ICON[s.kind]} ${esc(s.label)}`, s.description, cur && s.name === cur.name)).join('');
  $('#outErr').textContent = o.error || (o.sinks.length ? '' : 'No audio outputs found. Plug in a USB sound card, connect a speaker or check PipeWire.');
}

export async function loadOutputs() { renderOutputs(await api('/api/outputs')); }

export async function loadBluetooth() {
  const b = await api('/api/bluetooth');
  $('#btState').textContent = b.powered ? (b.error ? `⚠ ${b.error}` : '') : 'Bluetooth adapter off or missing';
  renderDevices(b.devices);
}

function renderDevices(devs) {
  $('#btDevices').innerHTML = devs.map(d => `<li><div class="t"><b>${d.audio ? '🔊' : '📱'} ${esc(d.name)}
    ${d.connected ? '<span class="pill on">connected</span>' : ''}${d.remembered ? '<span class="pill">remembered</span>' : ''}</b>
    <small>${esc(d.mac)}${d.paired ? ' · paired' : ''}${d.audio ? '' : ' · not a speaker?'}</small></div>
    <span class="admin-only">${d.connected ? `<button data-bt="disconnect" data-mac="${d.mac}">Disconnect</button>` : `<button class="primary" data-bt="connect" data-mac="${d.mac}">Connect</button>`}
    ${d.paired ? `<button data-bt="forget" data-mac="${d.mac}">Forget</button>` : ''}</span></li>`).join('')
    || '<li class="muted">No devices yet – tap Scan</li>';
}

export function initOutput(refreshState) {
  $('#sinks').onchange = async e => {
    if (e.target.name !== 'out') return;
    try { renderOutputs(await api('/api/outputs', { method: 'POST', body: { preference: e.target.value } })); toast('Output switched'); } catch (err) { toast(err.message); loadOutputs(); }
  };
  $('#testTone').onclick = () => api('/api/outputs/test', { method: 'POST' }).then(() => toast('🔔')).catch(e => toast(e.message));
  $('#refreshOut').onclick = () => { loadOutputs(); loadBluetooth(); };
  $('#btScan').onclick = async () => {
    $('#btScan').disabled = true; $('#btState').textContent = 'Scanning…';
    try { renderDevices(await api('/api/bluetooth/scan?seconds=8', { method: 'POST' })); $('#btState').textContent = ''; } catch (e) { toast(e.message); }
    $('#btScan').disabled = false;
  };
  $('#btDevices').onclick = async e => {
    const b = e.target.closest('button[data-bt]'); if (!b) return;
    b.disabled = true; $('#btState').textContent = b.dataset.bt === 'connect' ? 'Pairing & connecting (up to 30 s)…' : '';
    try {
      const r = await api(`/api/bluetooth/${b.dataset.mac}/${b.dataset.bt}`, { method: 'POST' });
      if (b.dataset.bt === 'connect') toast(r.connected ? 'Connected 🔵' : `Failed: ${r.error || 'unknown'}`);
    } catch (err) { toast(err.message); }
    loadBluetooth(); loadOutputs();
  };
  $('#pin').value = store.pin;
  $('#pinSave').onclick = () => { store.pin = $('#pin').value.trim(); refreshState(); toast('Saved'); };
}

export function renderAdmin(st) {
  const admin = st.admin;
  document.body.classList.toggle('admin', admin);
  $('#adminState').textContent = !st.pins.admin ? 'No admin PIN set – everyone can control the PA.' : admin ? '✅ Admin unlocked' : '🔒 Enter the admin PIN to change output, schedules and playback.';
  $('#ver').textContent = `v${st.version}${st.mock_audio ? ' · mock audio' : ''}`;
  const https = `https://${location.hostname}${st.portal.https_port === 443 ? '' : ':' + st.portal.https_port}/`;
  $('#secureWarn').classList.toggle('hidden', window.isSecureContext);
  $('#httpsLink').href = https + location.hash;
}
