import { notifyTest } from '../api';

export function SystemTab({ state, run, push }) {
  if (!state) return <p class="note">Durum bekleniyor…</p>;
  const n = state.notify || {}, clip = state.clip || {};
  const testNotify = async () => {
    try {
      const r = await notifyTest();
      push(r.ok ? 'Test mesajı gönderildi' : `Telegram: ${r.detail}`, r.ok ? 'info' : 'error');
    } catch (e) { push(e.message, 'error'); }
  };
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
      <div class="card">
        <div class="card-title">Bildirimler (Telegram)</div>
        <dl class="facts">
          <dt>Telegram</dt>
          <dd>{n.configured ? 'Ayarlı' : 'Ayarsız'}{!n.configured && <span class="badge warn">.env</span>}</dd>
          <dt>Gönderim</dt><dd>{n.enabled ? 'Açık' : 'Kapalı'}</dd>
          <dt>Gönderilen</dt><dd>{n.sent || 0}</dd>
          <dt>Olay klibi</dt>
          <dd>{clip.enabled ? `Açık (önce ${clip.pre} sn + sonra ${clip.post} sn)` : 'Kapalı (ffmpeg yok)'}</dd>
        </dl>
        {n.last_error && <p class="note bad">Son hata: {n.last_error}</p>}
        {!n.configured && <p class="note">.env dosyasına TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID yaz, uygulamayı yeniden başlat.</p>}
        <div class="row">
          <button class="btn grow" disabled={!n.configured} onClick={() => run('toggle_notify')}>{n.enabled ? 'Kapat' : 'Aç'}</button>
          <button class="btn primary grow" disabled={!n.configured} onClick={testNotify}>Test mesajı</button>
        </div>
      </div>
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
