import { useEffect, useState } from 'preact/hooks';
import { getMedia } from '../api';
import { fmtTime } from '../hooks';

export function SourceTab({ state, run, push }) {
  const [videos, setVideos] = useState([]);
  const [url, setUrl] = useState('');

  const loadMedia = () => getMedia().then(m => setVideos(m.videos || []))
    .catch(e => push(`Video listesi alınamadı: ${e.message}`, 'error'));
  useEffect(() => { loadMedia(); }, []);

  const connect = async (source) => {
    await run('set_source', { source: String(source) });
    push(`Bağlanılıyor: ${String(source).slice(0, 40)}`);
  };

  const src = state && state.source;
  const pb = state && state.playback;
  const pct = pb && pb.dur > 0 ? Math.min(100, (pb.pos / pb.dur) * 100) : 0;
  return (
    <div class="stack">
      <div class={`card ${src && src.error ? 'bad' : src && src.connecting ? 'warn' : ''}`}>
        <div class="card-title">Etkin kaynak</div>
        <div class="card-main">{src ? src.label || '—' : '—'}</div>
        {src && src.connecting && <div class="note warn">Bağlanıyor: {src.pending}</div>}
        {src && src.error && <div class="note bad">{src.error}</div>}
      </div>

      {pb && (
        <div class="player">
          <div class="progress" aria-hidden="true"><i style={{ width: `${pct}%` }} /></div>
          <div class="row between muted">
            <span>{pb.seekable ? `${fmtTime(pb.pos)} / ${fmtTime(pb.dur)}` : 'Canlı (sarma yok)'}</span>
            <span>{pb.paused ? 'DURAKLATILDI' : 'OYNATILIYOR'}</span>
          </div>
          <div class="row">
            <button class="btn" disabled={!pb.seekable} onClick={() => run('seek_back', { amount: 10 })}>−10 sn</button>
            <button class="btn primary grow" onClick={() => run('play_pause')}>{pb.paused ? 'Devam' : 'Duraklat'}</button>
            <button class="btn" disabled={!pb.seekable} onClick={() => run('seek_fwd', { amount: 10 })}>+10 sn</button>
          </div>
        </div>
      )}

      <div class="field">
        <label>Kamera</label>
        <div class="row">
          {[0, 1, 2].map(i => <button key={i} class="btn grow" onClick={() => connect(i)}>CAM {i}</button>)}
        </div>
      </div>

      <div class="field">
        <div class="row between"><label>Video_Analiz</label>
          <button class="btn small ghost" onClick={loadMedia}>Yenile</button></div>
        <div class="checklist short">
          {videos.length === 0 && <p class="note">Klasör boş.</p>}
          {videos.map(v => <button key={v} class="check" onClick={() => connect(v)}><span>{v}</span></button>)}
        </div>
      </div>

      <div class="field">
        <label>URL (RTSP, HTTP, YouTube)</label>
        <div class="row">
          <input class="input grow" placeholder="rtsp://… veya https://youtube.com/…" value={url}
                 onInput={e => setUrl(e.currentTarget.value)}
                 onKeyDown={e => { if (e.key === 'Enter' && url.trim()) connect(url.trim()); }} />
          <button class="btn primary" disabled={!url.trim()} onClick={() => connect(url.trim())}>Bağlan</button>
        </div>
      </div>
    </div>
  );
}
