export function Toasts({ toasts }) {
  return (
    <div class="toasts" aria-live="polite">
      {toasts.map(t => <div key={t.id} class={`toast ${t.kind}`}>{t.text}</div>)}
    </div>
  );
}

export function AlarmBanner({ alarm, onClose }) {
  const when = alarm.ts ? new Date(alarm.ts * 1000).toLocaleTimeString('tr-TR') : '';
  return (
    <div class="alarm-banner" role="alert">
      <strong>ALARM</strong>
      <span>{alarm.label || 'Hedef'}{alarm.id != null ? ` #${alarm.id}` : ''} {when}</span>
      {alarm.image && <a class="btn small" href={`/evidence_captures/${alarm.image}`} target="_blank" rel="noopener">Kanıtı gör</a>}
      <button class="btn small ghost" onClick={onClose} aria-label="Kapat">×</button>
    </div>
  );
}

export function ClipModal({ name, onClose }) {
  return (
    <div class="modal-backdrop" onClick={onClose}>
      <div class="modal panel clip" role="dialog" aria-modal="true" onClick={e => e.stopPropagation()}>
        <video src={`/evidence_captures/${name}`} controls autoplay playsinline />
        <div class="row end">
          <a class="btn" href={`/evidence_captures/${name}`} download>İndir</a>
          <button class="btn" onClick={onClose}>Kapat</button>
        </div>
      </div>
    </div>
  );
}

export function ConfirmDialog({ title, text, confirmLabel, onConfirm, onCancel }) {
  return (
    <div class="modal-backdrop" onClick={onCancel}>
      <div class="modal panel" role="dialog" aria-modal="true" onClick={e => e.stopPropagation()}>
        <h3>{title}</h3>
        <p>{text}</p>
        <div class="row end">
          <button class="btn ghost" onClick={onCancel}>Vazgeç</button>
          <button class="btn danger" onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}
