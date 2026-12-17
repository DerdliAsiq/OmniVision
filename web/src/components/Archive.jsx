import { useEffect, useState } from 'preact/hooks';
import { getLogs, getSummary, wipeAll } from '../api';
import { ConfirmDialog, ClipModal } from './Feedback';

const FILTERS = [['', 'Tümü'], ['ALARM', 'Alarm'], ['ANOMALY', 'Anomali'], ['STANDARD', 'Standart']];
const PAGE = 50;

export function Archive({ push }) {
  const [summary, setSummary] = useState({ total: 0, anomalies: 0, alarms: 0 });
  const [rows, setRows] = useState([]);
  const [q, setQ] = useState('');
  const [kind, setKind] = useState('');
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [confirmWipe, setConfirmWipe] = useState(false);
  const [clip, setClip] = useState(null);

  const query = kind || q;
  const load = async (reset) => {
    setLoading(true);
    try {
      const offset = reset ? 0 : rows.length;
      const data = await getLogs(query, PAGE, offset);
      setRows(reset ? data : [...rows, ...data]);
      setMore(data.length === PAGE);
    } catch (e) { push(`Loglar alınamadı: ${e.message}`, 'error'); }
    setLoading(false);
  };
  const loadSummary = () => getSummary().then(setSummary).catch(() => {});

  useEffect(() => { loadSummary(); load(true); }, [kind]);

  const wipe = async () => {
    setConfirmWipe(false);
    try { await wipeAll(); push('Loglar ve alarm görselleri silindi'); loadSummary(); load(true); }
    catch (e) { push(e.message, 'error'); }
  };

  return (
    <main class="archive">
      <section class="summary">
        <div class="stat"><span>Toplam hedef (24 sa)</span><b>{summary.total}</b></div>
        <div class="stat warn"><span>Anomali</span><b>{summary.anomalies}</b></div>
        <div class="stat bad"><span>Alarm</span><b>{summary.alarms}</b></div>
      </section>

      <section class="panel filters">
        <div class="row wrap">
          <input class="input grow" placeholder="Sınıf ara (örn. PERSON)" value={q}
                 onInput={e => { setQ(e.currentTarget.value); setKind(''); }}
                 onKeyDown={e => { if (e.key === 'Enter') load(true); }} />
          <button class="btn primary" onClick={() => load(true)}>Sorgula</button>
        </div>
        <div class="row wrap">
          {FILTERS.map(([v, l]) => (
            <button key={v} class={`pill ${kind === v ? 'on' : ''}`} onClick={() => { setKind(v); setQ(''); }}>{l}</button>
          ))}
          <span class="grow" />
          <a class="btn" href="/api/export_csv">CSV indir</a>
          <button class="btn danger" onClick={() => setConfirmWipe(true)}>Kayıtları sil</button>
        </div>
      </section>

      <section class="logs">
        <div class="logs-head" aria-hidden="true">
          <span>Zaman</span><span>ID</span><span>Sınıf</span><span>Tür</span><span>Süre</span><span>Güven</span><span>Kanıt</span>
        </div>
        {rows.length === 0 && !loading && <p class="note">Kayıt yok.</p>}
        {rows.map(r => {
          const fname = r.image_path ? String(r.image_path).split(/[/\\]/).pop() : '';
          const cname = r.clip_ready && r.clip_path ? String(r.clip_path).split(/[/\\]/).pop() : '';
          return (
            <article class={`log ${r.event_type.toLowerCase()}`} key={r.id}>
              <span data-l="Zaman">{r.timestamp}</span>
              <span data-l="ID">#{r.object_id}</span>
              <span data-l="Sınıf" class="cls">{r.label}</span>
              <span data-l="Tür"><i class={`badge ${r.event_type.toLowerCase()}`}>{r.event_type}</i></span>
              <span data-l="Süre">{r.duration_sec}s</span>
              <span data-l="Güven">%{Math.round(r.confidence * 100)}</span>
              <span data-l="Kanıt" class="evid">
                {fname ? <a class="btn small" href={`/evidence_captures/${fname}`} target="_blank" rel="noopener">Foto</a> : '—'}
                {cname && <button class="btn small primary" onClick={() => setClip(cname)}>Klip</button>}
              </span>
            </article>
          );
        })}
        {more && <button class="btn block" disabled={loading} onClick={() => load(false)}>{loading ? 'Yükleniyor…' : 'Daha fazla'}</button>}
      </section>

      {clip && <ClipModal name={clip} onClose={() => setClip(null)} />}
      {confirmWipe && (
        <ConfirmDialog title="Tüm kayıtlar silinsin mi?"
          text="İstihbarat logları ve ALARM kanıt görselleri kalıcı olarak silinir. Bu işlem geri alınamaz."
          confirmLabel="Evet, sil" onConfirm={wipe} onCancel={() => setConfirmWipe(false)} />
      )}
    </main>
  );
}
