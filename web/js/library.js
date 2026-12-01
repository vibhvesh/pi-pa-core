// Library tab: folders, playlists, search, play now / queue, multi-select for schedules.
import { $, api, esc, fmtDur, store, toast } from './api.js';
import { selection } from './selection.js';

let tracks = [], selecting = false, timer;

const play = async (target, mode) => {
  try {
    const r = await api('/api/play', { method: 'POST', body: { target, mode, added_by: store.name } });
    toast(`${mode === 'now' ? 'Playing' : 'Queued'} ${r.count} track${r.count > 1 ? 's' : ''}${r.deferred_by_ptt ? ' (after the current talk)' : ''}`);
  } catch (e) { toast(e.message); }
};
const currentTarget = () => {
  const f = $('#folder').value, q = $('#search').value.trim();
  if (!q && f !== '') return { type: 'folder', folder: f };
  return { type: 'tracks', ids: tracks.map(t => t.id) };
};

export async function loadFolders() {
  const [folders, pls, stats] = await Promise.all([api('/api/library/folders'), api('/api/library/playlists'), api('/api/library/stats')]);
  const keep = $('#folder').value;
  const opts = `<option value="">All music</option>` + folders.map(f => `<option value="${esc(f.folder)}">${esc(f.folder || '(top level)')} (${f.count})</option>`).join('');
  $('#folder').innerHTML = opts; $('#folder').value = keep;
  $('#sFolder').innerHTML = `<option value="*">All music</option>` + folders.map(f => `<option value="${esc(f.folder)}">${esc(f.folder || '(top level)')} (${f.count})</option>`).join('');
  $('#sPlaylist').innerHTML = pls.map(p => `<option value="${p.id}">${esc(p.name)} (${p.count})</option>`).join('') || '<option value="">(no .m3u playlists)</option>';
  $('#plCount').textContent = `(${pls.length})`;
  $('#playlists').innerHTML = pls.map(p => `<li><div class="t"><b>${esc(p.name)}</b><small>${p.count} tracks</small></div>
    <button data-pl="${p.id}" data-mode="now">▶</button><button data-pl="${p.id}" data-mode="queue">＋</button></li>`).join('') || '<li class="muted">Put .m3u files in a "playlists" folder</li>';
  $('#libInfo').textContent = `${stats.tracks} tracks · ${stats.hours} h total · sources: ${(stats.roots || []).join(', ') || 'none'}`;
}

export async function loadTracks() {
  const q = $('#search').value.trim(), f = $('#folder').value;
  const qs = new URLSearchParams({ q, limit: 500 }); if (f !== '') qs.set('folder', f);
  tracks = await api('/api/library?' + qs);
  renderTracks();
}

function renderTracks() {
  $('#tracks').innerHTML = tracks.map(t => `<li class="${selection.ids.has(t.id) ? 'picked' : ''}" data-id="${t.id}">
    ${selecting ? `<input type="checkbox" class="sel" data-sel="${t.id}" ${selection.ids.has(t.id) ? 'checked' : ''}>` : ''}
    <div class="t"><b>${esc(t.title)}</b><small>${esc(t.artist || '')} ${fmtDur(t.duration)} · ${esc(t.folder || 'top')}</small></div>
    <button data-now="${t.id}">▶</button><button data-add="${t.id}">＋</button></li>`).join('')
    || '<li class="muted">No tracks. Copy music into the media folder (or plug in a USB stick) and tap Rescan.</li>';
}

function renderSel() {
  const n = selection.ids.size;
  $('#selBar').classList.toggle('hidden', !selecting && !n);
  $('#selCount').textContent = `${n} selected`;
}

export function initLibrary(goSchedule) {
  $('#search').oninput = () => { clearTimeout(timer); timer = setTimeout(loadTracks, 250); };
  $('#folder').onchange = loadTracks;
  $('#playAll').onclick = () => tracks.length && play(currentTarget(), 'now');
  $('#queueAll').onclick = () => tracks.length && play(currentTarget(), 'queue');
  $('#selMode').onclick = () => { selecting = !selecting; $('#selMode').classList.toggle('primary', selecting); renderTracks(); renderSel(); };
  $('#rescan').onclick = async () => { try { const r = await api('/api/library/rescan', { method: 'POST' }); toast(`Rescanned: ${r.total} tracks (+${r.added} −${r.removed})`); await loadFolders(); await loadTracks(); } catch (e) { toast(e.message); } };
  $('#tracks').onclick = e => {
    const el = e.target;
    if (el.dataset.sel) { selection.toggle(el.dataset.sel); return; }
    if (el.dataset.now) play({ type: 'tracks', ids: [el.dataset.now] }, 'now');
    if (el.dataset.add) play({ type: 'tracks', ids: [el.dataset.add] }, 'queue');
  };
  $('#playlists').onclick = e => { const b = e.target.closest('button'); if (b) play({ type: 'playlist', id: b.dataset.pl }, b.dataset.mode); };
  $('#selPlay').onclick = () => selection.ids.size && play({ type: 'tracks', ids: selection.list() }, 'now');
  $('#selQueue').onclick = () => selection.ids.size && play({ type: 'tracks', ids: selection.list() }, 'queue');
  $('#selClear').onclick = () => { selection.clear(); selecting = false; $('#selMode').classList.remove('primary'); renderTracks(); };
  $('#selSchedule').onclick = () => selection.ids.size ? goSchedule() : toast('Select some tracks first');
  selection.onChange(() => { renderSel(); renderTracks(); });
  loadFolders().then(loadTracks).catch(e => toast(e.message));
}
