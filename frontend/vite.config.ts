import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],

  // VITE_BASE_PATH sets the deployment base for production builds.
  // Leave unset (default '/') for Docker/local deployment.
  // Set to '/<repo-name>/' when deploying to GitHub Pages — the workflow
  // passes this automatically as '/${{ github.event.repository.name }}/'.
  base: process.env.VITE_BASE_PATH ?? '/',

  server: {
    port: 5173,
    // Proxy API calls to the FastAPI backend in development.
    // Set VITE_API_BASE_URL='' (empty) in .env to use this proxy.
    proxy: {
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
      '/health': { target: 'http://localhost:8000', changeOrigin: true },
    },
  },
});
