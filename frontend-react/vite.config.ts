import { fileURLToPath } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'
import { createGateway } from './gateway.mjs'

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, '..', ''), ...loadEnv(mode, '.', ''), ...process.env }
  const gateway = createGateway(env)
  return {
    plugins: [react(), tailwind(), {
      name: 'smartretail-api',
      configureServer(server) { server.middlewares.use(gateway) },
      configurePreviewServer(server) { server.middlewares.use(gateway) },
    }],
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  }
})
