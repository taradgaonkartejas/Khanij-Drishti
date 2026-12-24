import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5180,
    strictPort: true,
    // Links to the officer app work in development while the Docker stack is up.
    proxy: { '/app': 'http://localhost:8080', '/api': 'http://localhost:8080' },
  },
  preview: { port: 4180, strictPort: true },
  build: {
    // three.js alone is ~700 kB and drei/fiber add the rest; it only loads with the lazy 3D chunks.
    chunkSizeWarningLimit: 1300,
    rollupOptions: {
      output: {
        manualChunks(id) {
          // Vite's import() helper must not land in the three chunk, or the first load pulls it in.
          if (id.includes('vite/preload-helper')) return 'react'
          if (/node_modules[\\/](react|react-dom|scheduler)[\\/]/.test(id)) return 'react'
          if (/node_modules[\\/](three|three-stdlib|@react-three)[\\/]/.test(id)) return 'three'
          if (/node_modules[\\/](gsap|lenis)[\\/]/.test(id)) return 'gsap'
        },
      },
    },
  },
})
