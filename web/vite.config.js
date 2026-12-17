import { defineConfig } from 'vite';
import preact from '@preact/preset-vite';

// Derlenmis cikti ../static'e gider ve repoda tutulur (Pi'de Node gerekmez).
export default defineConfig({
  plugins: [preact()],
  build: { outDir: '../static', emptyOutDir: true, assetsDir: 'assets' },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/video_feed': 'http://127.0.0.1:8000',
      '/evidence_captures': 'http://127.0.0.1:8000',
    },
  },
});
