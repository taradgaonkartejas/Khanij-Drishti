import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import cesium from 'vite-plugin-cesium';

// `npm run dev` proxies /api to the FastAPI container on localhost:8000.
export default defineConfig({
  // The landing page is served at /; this app lives under /app/ on the same host.
  base: '/app/',
  plugins: [
    react(),
    cesium(),
    // The Cesium plugin copies its files to dist/<base>/cesium, so the app has to build into dist/<base> too.
    // Set after cesium() on purpose: that plugin must still see the default outDir.
    { name: 'build-into-base', config: () => ({ build: { outDir: 'dist/app' } }) },
  ],
  server: {
    host: '0.0.0.0',
    allowedHosts: true,
    port: 5173,
    proxy: { '/api': { target: process.env.API_URL ?? 'http://localhost:8000', rewrite: (p) => p.replace(/^\/api/, '') } },
  },
});
