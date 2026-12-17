function Chip({ label, value, kind }) {
  return (
    <div class={`chip ${kind || ''}`}>
      <span class="chip-label">{label}</span>
      <span class="chip-value">{value}</span>
    </div>
  );
}

export function StatusBar({ state, error, view, onView }) {
  const online = !!state && !error;
  const src = state && state.source;
  let srcText = '—', srcKind = '';
  if (src) {
    if (src.connecting) { srcText = `Bağlanıyor: ${src.pending}`; srcKind = 'warn'; }
    else if (src.error) { srcText = 'Kaynak hatası'; srcKind = 'bad'; }
    else srcText = src.label || '—';
  }
  return (
    <header class="statusbar">
      <div class="brand">
        <span class={`dot ${online ? 'live' : 'dead'}`} aria-hidden="true" />
        <h1>OMNIVISION</h1>
        {state && <small>v{state.version}</small>}
      </div>
      <div class="chips">
        <Chip label="Bağlantı" value={online ? 'Çevrimiçi' : 'Kopuk'} kind={online ? 'ok' : 'bad'} />
        <Chip label="Kaynak" value={srcText} kind={srcKind} />
        <Chip label="FPS" value={state ? state.fps : '—'} />
        <Chip label="Alarm modu" value={state ? (state.alarm_mode ? 'Açık' : 'Kapalı') : '—'} kind={state && state.alarm_mode ? 'bad' : ''} />
        <Chip label="Tehdit" value={state ? (state.threat ? 'VAR' : 'Yok') : '—'} kind={state && state.threat ? 'bad' : ''} />
      </div>
      <nav class="viewswitch">
        <button class={`tab ${view === 'ops' ? 'active' : ''}`} onClick={() => onView('ops')}>Operasyon</button>
        <button class={`tab ${view === 'archive' ? 'active' : ''}`} onClick={() => onView('archive')}>Arşiv</button>
      </nav>
    </header>
  );
}
