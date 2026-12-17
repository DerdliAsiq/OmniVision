import { useEffect, useState } from 'preact/hooks';

export function VideoPanel({ threat }) {
  const [failed, setFailed] = useState(false);
  const [nonce, setNonce] = useState(0);

  // Akis koparsa 5 sn'de bir kendiliginden yeniden dene.
  useEffect(() => {
    if (!failed) return;
    const t = setTimeout(() => { setFailed(false); setNonce(n => n + 1); }, 5000);
    return () => clearTimeout(t);
  }, [failed]);

  return (
    <div class={`video panel ${threat ? 'threat' : ''}`}>
      <img key={nonce} src={`/video_feed?n=${nonce}`} alt="Canlı görüntü"
           onError={() => setFailed(true)} class={failed ? 'hidden' : ''} />
      {failed && (
        <div class="video-empty">
          <p>Görüntü alınamıyor</p>
          <button class="btn" onClick={() => { setFailed(false); setNonce(n => n + 1); }}>Yeniden dene</button>
        </div>
      )}
      {threat && <div class="video-flag">TEHDİT</div>}
    </div>
  );
}
