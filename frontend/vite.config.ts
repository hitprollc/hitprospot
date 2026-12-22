import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const api = process.env.HPS_API_URL || 'http://localhost:8000'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    // deux applications : tableau de bord (/) et application client (/app/)
    rollupOptions: { input: { main: 'index.html', app: 'app/index.html' } },
  },
  server: {
    proxy: { '/api': api, '/portal': api, '/buy': api },
  },
})
