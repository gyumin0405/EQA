import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The backend (FastAPI, 127.0.0.1:8765) serves the API and the posters; in development Vite forwards to it.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8765',
      '/posters': 'http://127.0.0.1:8765',
    },
  },
})
