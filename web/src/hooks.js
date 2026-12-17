import { useEffect, useRef, useState, useCallback } from 'preact/hooks';
import { getState } from './api';

/** /api/state'i periyodik okur. Hata olursa son durumu korur ve offline isaretler. */
export function useServerState(intervalMs = 1000) {
  const [state, setState] = useState(null);
  const [error, setError] = useState(null);
  const alive = useRef(true);
  const refresh = useCallback(async () => {
    try {
      const s = await getState();
      if (!alive.current) return;
      setState(s); setError(null);
    } catch (e) {
      if (alive.current) setError(e);
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    refresh();
    const t = setInterval(refresh, intervalMs);
    return () => { alive.current = false; clearInterval(t); };
  }, [refresh, intervalMs]);
  return { state, error, refresh };
}

/** Toast kuyrugu: { id, kind, text } */
export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const push = useCallback((text, kind = 'info') => {
    const id = Math.random().toString(36).slice(2);
    setToasts(t => [...t.slice(-3), { id, kind, text }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), kind === 'error' ? 6000 : 3000);
  }, []);
  return { toasts, push };
}

export const fmtTime = (sec) => {
  const s = Math.max(0, Math.round(sec || 0));
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
};
