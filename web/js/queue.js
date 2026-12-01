// Queue tab: now playing (queue or schedule layer), transport, volume, up next.
import { $, api, esc, fmtDur, store, toast } from './api.js';

export function initQueue() {
  document.querySelectorAll('.transport button').forEach(b => b.onclick = () => api(`/api/player/${b.dataset.act}`, { method: 'POST' }).catch(e => toast(e.message)));
  $('#volume').onchange = e => api('/api/volume', { method: 'POST', body: { level: +e.target.value } }).catch(err => toast(err.message));
  $('#clearQueue').onclick = () => confirm('Clear the whole queue?') && api('/api/queue/clear', { method: 'POST' }).catch(e => toast(e.message));
  $('#queue').onclick = async e => {
    const b = e.target.closest('button[data-del]'); if (!b) return;
    try { await api(`/api/queue/${b.dataset.del}?name=${encodeURIComponent(store.name)}`, { method: 'DELETE' }); } catch (err) { toast(err.message); }
  };
}

export function renderPlayer(p) {
  const c = p.current, b = p.schedule_block;
  $('#nowLayer').textContent = p.ptt_hold ? '🎙️ Talk in progress – music paused' :
    p.layer === 'schedule' && b ? `⏰ Schedule "${b.name}" (${b.total - b.left}/${b.total})` : 'Now playing';
  $('#nowTitle').textContent = c ? c.title : (p.stopped ? 'Stopped' : '—');
  $('#nowSub').textContent = c ? [c.artist, fmtDur(c.duration), c.added_by && `by ${c.added_by}`, p.paused && '⏸ paused', `🔊 ${p.effective_volume}`].filter(Boolean).join(' · ') : '';
  if (document.activeElement !== $('#volume')) $('#volume').value = p.volume;
  $('#deferred').classList.toggle('hidden', !p.deferred.length);
  $('#deferred').textContent = `⏳ Waiting for talk to end: ${p.deferred.join(', ')}`;
  $('#queue').innerHTML = p.queue.items.map((it, i) => `<li><div class="t"><b>${i + 1}. ${esc(it.title)}</b><small>${esc(it.artist || '')} ${fmtDur(it.duration)} · ${esc(it.added_by || '')}${it.start ? ' · resumes' : ''}</small></div>
    <button data-del="${it.qid}">✕</button></li>`).join('') || '<li class="muted">Queue empty – add songs from Library</li>';
}
