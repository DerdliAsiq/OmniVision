import { useEffect, useMemo, useState } from 'preact/hooks';
import { getModels, selectModel } from '../api';

const GPU = { cpu_ok: 'CPU yeterli', gpu_recommended: 'GPU önerilir', gpu_required: 'GPU gerekir' };
const DEFAULT_PROMPTS = 'person, boat, ship, buoy';

function Meter({ label, value }) {
  return (
    <div class="meter" title={`${label}: ${value}/5 (göreceli tahmin)`}>
      <span>{label}</span>
      <i aria-hidden="true">{[1, 2, 3, 4, 5].map(n => <b key={n} class={n <= value ? 'on' : ''} />)}</i>
    </div>
  );
}

export function ModelTab({ state, push }) {
  const [data, setData] = useState(null);
  const [family, setFamily] = useState('all');
  const [prompts, setPrompts] = useState(DEFAULT_PROMPTS);
  const [asking, setAsking] = useState(null);   // prompt isteyen model kartı
  const live = state && state.model;
  const loading = live && live.loading;

  const load = () => getModels().then(setData).catch(e => push(`Modeller alınamadı: ${e.message}`, 'error'));
  useEffect(() => { load(); }, []);
  // Yükleme bitince (loading -> null) listeyi tazele: "indirildi / aktif" rozetleri güncellensin.
  useEffect(() => { if (!loading) load(); }, [loading, live && live.id]);
  useEffect(() => { if (live && live.prompts && live.prompts.length) setPrompts(live.prompts.join(', ')); }, [live && live.id]);

  const choose = async (m, withPrompts) => {
    try {
      const list = withPrompts ? prompts.split(',').map(s => s.trim()).filter(Boolean) : undefined;
      await selectModel(m.id, list);
      setAsking(null);
      push(`${m.label} yükleniyor… (eski model çalışmaya devam eder)`);
    } catch (e) { push(e.message, 'error'); }
  };

  const shown = useMemo(() => (data ? data.models.filter(m => family === 'all' || m.family === family) : []), [data, family]);
  if (!data) return <p class="note">Model listesi yükleniyor…</p>;
  const fam = data.families.find(f => f.id === family);
  const activeId = live ? live.id : data.id;

  return (
    <div class="stack">
      <div class={`card ${live && live.error ? 'bad' : loading ? 'warn' : ''}`}>
        <div class="card-title">Etkin model</div>
        <div class="card-main">{live ? live.label : '—'}</div>
        {loading && <div class="note warn">Yükleniyor: {loading} — ilk seçimde indirme sürebilir; eski model çalışmaya devam ediyor.</div>}
        {live && live.error && <div class="note bad">Yüklenemedi: {live.error}</div>}
        {live && live.note && <div class="note warn">{live.note}</div>}
      </div>

      <div class="chips-row" role="tablist">
        <button class={`pill ${family === 'all' ? 'on' : ''}`} onClick={() => setFamily('all')}>Tümü</button>
        {data.families.map(f => (
          <button key={f.id} class={`pill ${family === f.id ? 'on' : ''}`} onClick={() => setFamily(f.id)}>{f.label}</button>
        ))}
      </div>
      {fam && <p class="note">{fam.description}</p>}

      {shown.map(m => {
        const isActive = m.id === activeId;
        const ask = asking === m.id;
        return (
          <article key={m.id} class={`model ${isActive ? 'active' : ''}`}>
            <header>
              <h4>{m.label}</h4>
              <div class="row wrap">
                <span class="badge">{m.license}</span>
                <span class={`badge ${m.gpu === 'gpu_required' ? 'warn' : ''}`}>{GPU[m.gpu]}</span>
                {isActive && <span class="badge ok">AKTİF</span>}
              </div>
            </header>
            <p>{m.description}</p>
            <div class="row between">
              <Meter label="Hız" value={m.speed} />
              <Meter label="Doğruluk" value={m.accuracy} />
            </div>
            <div class="row between muted small">
              <span>{m.size_mb ? `${m.size_mb} MB` : 'boyut ilk indirmede'} · {m.downloaded ? 'diskte' : 'indirilecek'}</span>
              {!m.available && <span class="badge warn">paket kurulu değil</span>}
            </div>
            {ask && (
              <div class="field">
                <label>Sınıflar (virgülle; İngilizce yazarsan daha doğru çalışır)</label>
                <input class="input" value={prompts} onInput={e => setPrompts(e.currentTarget.value)}
                       placeholder="person, boat, ship, buoy" />
              </div>
            )}
            <div class="row">
              {m.open_vocab && ask
                ? <button class="btn primary grow" disabled={!!loading} onClick={() => choose(m, true)}>Yükle</button>
                : <button class={`btn grow ${isActive ? '' : 'primary'}`} disabled={!!loading || !m.available || (isActive && !m.open_vocab)}
                          onClick={() => (m.open_vocab ? setAsking(m.id) : choose(m, false))}>
                    {isActive ? (m.open_vocab ? 'Sınıfları değiştir' : 'Aktif') : 'Seç'}
                  </button>}
              {ask && <button class="btn ghost" onClick={() => setAsking(null)}>Vazgeç</button>}
            </div>
          </article>
        );
      })}
      <p class="note">Hız/doğruluk çubukları <b>göreceli tahmindir</b>, ölçüm değildir. Kendi videonda karşılaştırmak için: <code>python tools/compare_models.py video.mp4</code>. Modeli değiştirince seçili hedefler isimle yeni modele taşınır.</p>
    </div>
  );
}
