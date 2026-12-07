import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// Static build for Azure Static Web Apps. The /api/* routes are served by the
// linked Azure Functions app in production; in local dev they are proxied to
// the Figura FastAPI BFF (plus /.auth SWA emulator).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const proxyTarget = env.VITE_API_PROXY || 'http://127.0.0.1:8000';
  return {
    plugins: [react()],
    build: {
      target: ['es2019', 'safari14'],
      sourcemap: mode !== 'production',
      cssCodeSplit: true,
      rollupOptions: {
        output: {
          manualChunks: { react: ['react', 'react-dom', 'react-router-dom'] }
        }
      }
    },
    server: {
      port: 5173,
      proxy: {
        '/api': { target: proxyTarget, changeOrigin: true },
        '/.auth': { target: proxyTarget, changeOrigin: true }
      }
    }
  };
});
