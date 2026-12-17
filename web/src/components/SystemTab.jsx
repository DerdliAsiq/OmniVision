export function SystemTab({ state, run }) {
  if (!state) return <p class="note">Durum bekleniyor…</p>;
  const l = state.lidar;
  return (
    <div class="stack">
      <dl class="facts">
        <dt>Sürüm</dt><dd>v{state.version}</dd>
        <dt>FPS</dt><dd>{state.fps}</dd>
        <dt>Sesli komut</dt><dd>{state.voice ? 'Açık' : 'Kapalı'}</dd>
        <dt>LiDAR</dt>
        <dd>{l.active ? (l.distance != null ? `${l.distance} cm` : 'Veri yok') : 'Kapalı'}
          {l.active && l.simulated && <span class="badge warn">SİMÜLASYON</span>}</dd>
        <dt>Hedefler</dt><dd>{state.targets.names.length ? state.targets.names.join(', ') : 'Yok'}</dd>
      </dl>
      <details class="fold">
        <summary>Sunucu sesi (sistem ses seviyesi)</summary>
        <p class="note warn">Bu düğmeler C2 sunucusunun hoparlör sesini değiştirir.</p>
        <div class="row">
          <button class="btn grow" onClick={() => run('vol_down')}>−%10</button>
          <button class="btn grow" onClick={() => run('vol_up')}>+%10</button>
          <button class="btn grow" onClick={() => run('vol_mute')}>Sessiz</button>
        </div>
        <button class="btn danger block" onClick={() => run('vol_max')}>Sesi tam aç (override)</button>
      </details>
    </div>
  );
}
