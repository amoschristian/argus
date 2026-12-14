import { defineConfig } from 'vite'
import preact from '@preact/preset-vite'

const api = process.env.ARGUS_API ?? 'http://127.0.0.1:9735'

export default defineConfig({
  plugins: [preact()],
  server: {
    port: 5173,
    proxy: {
      '/api': api,
    },
  },
})
