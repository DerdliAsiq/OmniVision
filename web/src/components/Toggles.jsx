const defs = (s) => [
  { label: 'Alarm', on: s.alarm_mode, action: 'toggle_alarm', danger: true },
  { label: 'HUD', on: s.hud, action: 'toggle_hud' },
  { label: 'Takip', on: s.tracking, action: 'toggle_track' },
  { label: 'Sanal çit', on: s.zones, action: 'toggle_zones' },
  { label: 'LiDAR', on: s.lidar.active, action: 'toggle_lidar' },
];

export function Toggles({ state, run }) {
  if (!state) return <div class="toggles"><p class="note">Durum bekleniyor…</p></div>;
  return (
    <div class="toggles">
      {defs(state).map(d => (
        <button key={d.action} aria-pressed={d.on}
                class={`toggle ${d.on ? 'on' : ''} ${d.danger ? 'danger' : ''}`}
                onClick={() => run(d.action)}>
          <span class="toggle-name">{d.label}</span>
          <span class="toggle-state">{d.on ? 'AÇIK' : 'KAPALI'}</span>
        </button>
      ))}
    </div>
  );
}
