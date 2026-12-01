// Schedule tab: list + add/edit form (folder | playlist | selected tracks, repeat, volume, shuffle).
import { $, api, esc, toast } from './api.js';
import { selection } from './selection.js';

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const REPEAT = { daily: 'every day', weekdays: 'weekdays', weekends: 'weekends', custom: 'custom', once: 'once' };
let editing = null, entries = [], editIds = null;

const describe = e => {
  const t = e.target;
  const what = t.type === 'folder' ? `📁 ${t.folder === '*' ? 'All music' : t.folder || 'top level'}` : t.type === 'playlist' ? `📃 playlist` : `🎵 ${t.ids.length} track(s)`;
  const when = e.repeat === 'custom' ? e.days.map(d => DAYS[d]).join(',') : e.repeat === 'once' ? e.date : REPEAT[e.repeat];
  return `${what} · ${when}${e.volume != null ? ` · 🔊${e.volume}` : ''}${e.shuffle ? ' · 🔀' : ''}`;
};

function syncForm() {
  const r = $('#sRepeat').value, t = $('#sType').value;
  $('#sDate').classList.toggle('hidden', r !== 'once');
  $('#sDays').classList.toggle('hidden', r !== 'custom');
  $('#sFolder').classList.toggle('hidden', t !== 'folder');
  $('#sPlaylist').classList.toggle('hidden', t !== 'playlist');
  $('#sTracks').classList.toggle('hidden', t !== 'tracks');
  const n = (editIds || selection.list()).length;
  $('#sTracks').textContent = n ? `${n} track(s) selected in Library` : 'Go to Library → ☑ Select, tick tracks, then "⏰ Schedule…"';
  $('#sVol').disabled = !$('#sVolOn').checked;
  $('#sVolV').textContent = $('#sVolOn').checked ? $('#sVol').value : 'keep';
}

function resetForm() {
  editing = null; editIds = null;
  $('#sFormTitle').textContent = 'Add schedule'; $('#sSave').textContent = 'Add'; $('#sCancel').classList.add('hidden');
  $('#sName').value = ''; $('#sErr').textContent = ''; syncForm();
}

function fill(e) {
  editing = e.id; editIds = e.target.type === 'tracks' ? e.target.ids : null;
  $('#sFormTitle').textContent = `Edit "${e.name}"`; $('#sSave').textContent = 'Save'; $('#sCancel').classList.remove('hidden');
  $('#sName').value = e.name; $('#sTime').value = e.time; $('#sRepeat').value = e.repeat; $('#sDate').value = e.date || '';
  document.querySelectorAll('#sDays input').forEach(i => { i.checked = e.days.includes(+i.value); });
  $('#sType').value = e.target.type;
  if (e.target.type === 'folder') $('#sFolder').value = e.target.folder;
  if (e.target.type === 'playlist') $('#sPlaylist').value = e.target.id;
  $('#sVolOn').checked = e.volume != null; if (e.volume != null) $('#sVol').value = e.volume;
  $('#sShuffle').checked = e.shuffle; syncForm();
  $('#sForm').scrollIntoView({ behavior: 'smooth' });
}

export function prepareFromSelection() {
  resetForm();
  $('#sType').value = 'tracks'; syncForm();
  $('#sName').focus();
}

export async function loadSchedule() {
  const d = await api('/api/schedule');
  entries = d.entries;
  $('#schedule').innerHTML = entries.map(e => `<li style="${e.enabled ? '' : 'opacity:.5'}"><div class="t"><b>${esc(e.time)} · ${esc(e.name)}</b>
    <small>${esc(describe(e))}${e.next_run ? ` · next ${esc(e.next_run.replace('T', ' '))}` : ''}</small></div>
    <span class="admin-only"><button data-run="${e.id}" title="Run now">▶</button><button data-edit="${e.id}">✎</button><button data-tog="${e.id}">${e.enabled ? '⏸' : '⏵'}</button><button data-del="${e.id}">✕</button></span></li>`).join('')
    || '<li class="muted">No schedules yet</li>';
  $('#fired').innerHTML = d.history.slice().reverse().map(h => `<li><span>${esc(h.at.replace('T', ' '))} · ${esc(h.name)}</span><span class="muted">${esc(h.status)}</span></li>`).join('') || '<li class="muted">—</li>';
}

export function initSchedule() {
  $('#sDays').innerHTML = DAYS.map((d, i) => `<label><input type="checkbox" value="${i}">${d}</label>`).join('');
  ['sRepeat', 'sType', 'sVolOn', 'sVol'].forEach(id => { $('#' + id).oninput = syncForm; });
  $('#sDate').value = new Date().toISOString().slice(0, 10);
  selection.onChange(syncForm);
  $('#sCancel').onclick = resetForm;
  $('#sSave').onclick = async () => {
    const type = $('#sType').value;
    const target = type === 'folder' ? { type, folder: $('#sFolder').value } : type === 'playlist' ? { type, id: $('#sPlaylist').value } : { type, ids: editIds || selection.list() };
    const body = {
      name: $('#sName').value.trim() || 'Schedule', time: $('#sTime').value, repeat: $('#sRepeat').value,
      days: [...document.querySelectorAll('#sDays input:checked')].map(i => +i.value),
      date: $('#sRepeat').value === 'once' ? $('#sDate').value : null,
      volume: $('#sVolOn').checked ? +$('#sVol').value : null, shuffle: $('#sShuffle').checked, target,
    };
    try {
      if (editing) await api(`/api/schedule/${editing}`, { method: 'PUT', body });
      else await api('/api/schedule', { method: 'POST', body });
      toast(editing ? 'Saved' : 'Schedule added'); if (type === 'tracks' && !editing) selection.clear();
      resetForm(); loadSchedule();
    } catch (e) { $('#sErr').textContent = e.message; }
  };
  $('#schedule').onclick = async e => {
    const b = e.target.closest('button'); if (!b) return;
    const ent = entries.find(x => x.id === (b.dataset.run || b.dataset.edit || b.dataset.tog || b.dataset.del));
    try {
      if (b.dataset.run) toast(`"${ent.name}": ${(await api(`/api/schedule/${ent.id}/run`, { method: 'POST' })).status}`);
      if (b.dataset.edit) return fill(ent);
      if (b.dataset.tog) { const { id, next_run, ...rest } = ent; await api(`/api/schedule/${id}`, { method: 'PUT', body: { ...rest, enabled: !ent.enabled } }); }
      if (b.dataset.del && confirm(`Delete "${ent.name}"?`)) await api(`/api/schedule/${ent.id}`, { method: 'DELETE' });
      loadSchedule();
    } catch (err) { toast(err.message); }
  };
  resetForm();
}
