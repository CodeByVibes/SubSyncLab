import { svelte } from '@sveltejs/vite-plugin-svelte'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [tailwindcss(), svelte()],
  server: {
    // `npm run dev` talks to a backend started with `uvicorn ... --port 8080`.
    proxy: { '/api': 'http://127.0.0.1:8080' },
  },
})
