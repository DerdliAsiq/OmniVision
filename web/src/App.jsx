import { useEffect, useRef, useState } from 'preact/hooks';
import { command } from './api';
import { useServerState, useToasts } from './hooks';
import { StatusBar } from './components/StatusBar';
import { VideoPanel } from './components/VideoPanel';
import { Toggles } from './components/Toggles';
import { TargetsTab } from './components/TargetsTab';
import { SourceTab } from './components/SourceTab';
import { SystemTab } from './components/SystemTab';
import { ModelTab } from './components/ModelTab';
import { Archive } from './components/Archive';
import { AlarmBanner, Toasts } from './components/Feedback';

const TABS = [
  { id: 'targets', label: 'Hedef' },
  { id: 'source', label: 'Kaynak' },
  { id: 'model', label: 'Model' },
  { id: 'system', label: 'Sistem' },
];

export function App() {
  const { state, error, refresh } = useServerState();
  const { toasts, push } = useToasts();
  const [view, setView] = useState('ops');
  const [tab, setTab] = useState('targets');
  const [banner, setBanner] = useState(null);
  const lastCount = useRef(null);

  // Yeni alarm olayi gelince banner goster (ilk yuklemede eski alarmlari gosterme).
  useEffect(() => {
    if (!state) return;
    const c = state.alarm.count;
    if (lastCount.current !== null && c > lastCount.current) {
      setBanner({ label: state.alarm.last_label, id: state.alarm.last_id, image: state.alarm.last_image, ts: state.alarm.last_ts });
    }
    lastCount.current = c;
  }, [state && state.alarm.count]);

  const run = async (action, extra) => {
    try {
      await command(action, extra);
      await refresh();
    } catch (e) {
      push(e.message, 'error');
    }
  };

  const offline = !!error && !state;
  return (
    <div class="app">
      <StatusBar state={state} error={error} view={view} onView={setView} />
      {banner && <AlarmBanner alarm={banner} onClose={() => setBanner(null)} />}
      {view === 'ops' ? (
        <main class="ops">
          <section class="ops-video">
            <VideoPanel threat={!!(state && state.threat)} />
            <Toggles state={state} run={run} />
          </section>
          <aside class="ops-side panel">
            <nav class="tabs" role="tablist">
              {TABS.map(t => (
                <button key={t.id} role="tab" aria-selected={tab === t.id}
                        class={`tab ${tab === t.id ? 'active' : ''}`} onClick={() => setTab(t.id)}>{t.label}</button>
              ))}
            </nav>
            <div class="tab-body">
              {offline && <p class="note warn">Sunucu durumu alınamıyor: {error.message}</p>}
              {tab === 'targets' && <TargetsTab state={state} run={run} push={push} />}
              {tab === 'source' && <SourceTab state={state} run={run} push={push} />}
              {tab === 'model' && <ModelTab state={state} push={push} />}
              {tab === 'system' && <SystemTab state={state} run={run} push={push} />}
            </div>
          </aside>
        </main>
      ) : (
        <Archive push={push} />
      )}
      <nav class="mobile-bar">
        <button class={`mbtn ${state && state.alarm_mode ? 'on danger' : ''}`} onClick={() => run('toggle_alarm')}>Alarm</button>
        <button class="mbtn" onClick={() => run('play_pause')}>{state && state.playback.paused ? 'Devam' : 'Duraklat'}</button>
        <button class="mbtn" onClick={() => setView(view === 'ops' ? 'archive' : 'ops')}>{view === 'ops' ? 'Arşiv' : 'Operasyon'}</button>
      </nav>
      <Toasts toasts={toasts} />
    </div>
  );
}
