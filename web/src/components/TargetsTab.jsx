import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { getClasses } from '../api';

export function TargetsTab({ state, run, push }) {
  const [classes, setClasses] = useState([]);
  const [filter, setFilter] = useState('');
  const [picked, setPicked] = useState(new Set());
  const dirty = useRef(false);

  useEffect(() => {
    getClasses().then(c => {
      setClasses(Object.entries(c).map(([id, name]) => [Number(id), String(name)]).sort((a, b) => a[1].localeCompare(b[1])));
    }).catch(e => push(`Sınıflar alınamadı: ${e.message}`, 'error'));
  }, []);

  // Sunucudaki kilitli hedefleri, kullanici elle degistirmedikce goster.
  const lockedKey = state ? state.targets.ids.join(',') : '';
  useEffect(() => {
    if (state && !dirty.current) setPicked(new Set(state.targets.ids));
  }, [lockedKey]);

  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    return classes.filter(([, n]) => !f || n.toLowerCase().includes(f));
  }, [classes, filter]);

  const toggle = (id) => {
    dirty.current = true;
    setPicked(p => { const n = new Set(p); n.has(id) ? n.delete(id) : n.add(id); return n; });
  };

  const lock = async (ids) => {
    await run('set_targets', { payload: ids });
    dirty.current = false;
    push(ids.length ? `${ids.length} hedef kilitlendi` : 'Hedefler temizlendi');
  };

  const locked = state ? state.targets.names : [];
  return (
    <div class="stack">
      {state && state.alarm_mode && locked.length === 0 && (
        <p class="note warn">Alarm modu açık ama hedef seçili değil: hiçbir nesne alarm üretmez.</p>
      )}
      <div class="field">
        <label>Kilitli hedefler</label>
        <div class="tags">
          {locked.length ? locked.map(n => <span class="tag" key={n}>{n}</span>) : <span class="muted">Yok</span>}
        </div>
      </div>
      <input class="input" placeholder="Sınıf ara (örn. person)" value={filter}
             onInput={e => setFilter(e.currentTarget.value)} />
      <div class="checklist" role="listbox" aria-multiselectable="true">
        {classes.length === 0 && <p class="note">Model sınıfları henüz hazır değil.</p>}
        {shown.map(([id, name]) => (
          <button key={id} role="option" aria-selected={picked.has(id)}
                  class={`check ${picked.has(id) ? 'on' : ''}`} onClick={() => toggle(id)}>
            <span class="check-id">{String(id).padStart(2, '0')}</span>
            <span>{name.toUpperCase()}</span>
          </button>
        ))}
      </div>
      <div class="row">
        <button class="btn primary grow" disabled={!dirty.current && picked.size === 0} onClick={() => lock([...picked])}>
          Kilitle ({picked.size})
        </button>
        <button class="btn ghost" onClick={() => { dirty.current = true; setPicked(new Set()); lock([]); }}>Temizle</button>
      </div>
    </div>
  );
}
