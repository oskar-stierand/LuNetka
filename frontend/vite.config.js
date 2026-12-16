import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

// In development the backend runs separately (uvicorn, default :8467); Vite proxies /api to it.
// LUNETKA_API points the proxy elsewhere, e.g. LUNETKA_API=http://127.0.0.1:8080 npm run dev.
// base './' makes every asset URL in the built index.html relative, so the same build
// works at the root (http://nas:8467/) and behind a reverse proxy under a subpath
// (https://proxy/lunetka/).
export default defineConfig({
  base: './',
  plugins: [svelte()],
  server: {
    port: 5173,
    proxy: { '/api': process.env.LUNETKA_API || 'http://127.0.0.1:8467' },
  },
  build: { outDir: 'dist', emptyOutDir: true },
});
