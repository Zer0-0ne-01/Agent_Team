import { defineConfig } from 'vitest/config';
import { loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_');
  const demoOnly = mode === 'public-demo' || env.VITE_DEMO_ONLY === 'true';
  const proxy = {
    '/api': { target: env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000', changeOrigin: true },
  };
  return {
    plugins: [react()],
    server: { proxy: demoOnly ? undefined : proxy },
    preview: { proxy: demoOnly ? undefined : proxy },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: './src/testSetup.ts',
      restoreMocks: true,
    },
  };
});
