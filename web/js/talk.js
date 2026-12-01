// Talk tab: hold-to-talk button + recent talk log.
import { $, esc, store } from './api.js';
import { PttClient } from './ptt.js';

const IDLE = 'Hold the button (or Space) and speak. Music pauses while you talk.';

export function initTalk() {
  const btn = $('#pttBtn'), label = $('#pttLabel'), status = $('#pttStatus');
  $('#name').value = store.name;
  $('#name').onchange = e => { store.name = e.target.value.trim(); };
  const ptt = new PttClient({
    getName: () => store.name, getPin: () => store.pin,
    onLevel: p => { $('#meterBar').style.width = `${Math.min(100, p * 140)}%`; },
    onFloor: () => {},
    onState: (s, info) => {
      btn.className = 'ptt ' + ({ req: 'req', live: 'live', busy: 'busy' }[s] || '');
      label.textContent = { idle: 'HOLD TO TALK', req: 'CONNECTING…', live: 'ON AIR – RELEASE TO STOP', busy: 'CHANNEL BUSY', error: 'HOLD TO TALK' }[s];
      status.textContent = s === 'busy' ? `${info} is talking – wait` : s === 'error' ? `⚠ ${info}` : s === 'live' ? 'You are live on the speakers' : IDLE;
      if (s === 'busy') setTimeout(() => { if (ptt.state === 'busy') ptt.setState('idle'); }, 2000);
    },
  });
  if (!store.name) $('#name').focus();
  const down = e => { e.preventDefault(); if (!store.name) store.name = $('#name').value.trim() || 'Guest'; ptt.press(); };
  const up = e => { e.preventDefault(); ptt.release(); };
  btn.addEventListener('pointerdown', down);
  ['pointerup', 'pointercancel', 'pointerleave'].forEach(ev => btn.addEventListener(ev, up));
  btn.addEventListener('contextmenu', e => e.preventDefault());
  const typing = () => ['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement.tagName);
  document.addEventListener('keydown', e => { if (e.code === 'Space' && !e.repeat && !typing() && $('#tab-talk').classList.contains('active')) down(e); });
  document.addEventListener('keyup', e => { if (e.code === 'Space' && !typing() && $('#tab-talk').classList.contains('active')) up(e); });
}

export function renderFloor(floor) {
  const t = floor && floor.talker, b = $('#talkBadge');
  b.classList.toggle('hidden', !t);
  if (t) b.textContent = `🔴 ${t.name}`;
  $('#talkLog').innerHTML = (floor?.recent || []).slice().reverse().map(r =>
    `<li><span>${esc(r.at)} · ${esc(r.name)}</span><span class="muted">${r.seconds}s</span></li>`).join('') || '<li class="muted">Nothing yet</li>';
}
