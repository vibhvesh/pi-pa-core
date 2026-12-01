// Entry point: tab navigation + wiring of the feature modules.
import { api, connectEvents } from './api.js';
import { initLibrary, loadFolders, loadTracks } from './library.js';
import { initOutput, loadBluetooth, loadOutputs, renderAdmin, renderOutputs } from './output.js';
import { initQueue, renderPlayer } from './queue.js';
import { initSchedule, loadSchedule, prepareFromSelection } from './schedule.js';
import { initTalk, renderFloor } from './talk.js';

const showTab = name => {
  document.querySelectorAll('nav button').forEach(x => x.classList.toggle('active', x.dataset.tab === name));
  document.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.id === 'tab-' + name));
  if (name === 'schedule') loadSchedule().catch(() => {});
  if (name === 'output') { loadOutputs().catch(() => {}); loadBluetooth().catch(() => {}); }
  history.replaceState(null, '', '#' + name);
};
document.querySelectorAll('nav button').forEach(b => b.onclick = () => showTab(b.dataset.tab));

const refreshState = async () => {
  const st = await api('/api/state');
  renderAdmin(st); renderPlayer(st.player); renderFloor(st.floor); renderOutputs(st.outputs);
};

initTalk(); initQueue(); initSchedule(); initOutput(refreshState);
initLibrary(() => { showTab('schedule'); prepareFromSelection(); });
refreshState();
if (location.hash && document.getElementById('tab-' + location.hash.slice(1))) showTab(location.hash.slice(1));
connectEvents(m => {
  if (m.type === 'player') renderPlayer(m.data);
  else if (m.type === 'floor') renderFloor(m.data);
  else if (m.type === 'outputs') renderOutputs(m.data);
  else if (m.type === 'library') { loadFolders(); loadTracks(); }
  else if (m.type === 'bluetooth') loadBluetooth().catch(() => {});
});
