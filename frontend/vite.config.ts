import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// The build writes into the Django app's static directory so `collectstatic`
// picks it up and WhiteNoise serves it.
//
// The JS/CSS/asset names carry a CONTENT HASH (the Vite default) on purpose.
// The old build used fixed names (assets/index.js) and WhiteNoise served them
// with no Cache-Control header, so browsers kept the stale bundle
// indefinitely and a search for a new Pokémon kept running the OLD code until
// a lucky cache flush. With hashed names every deploy is a brand-new file, so
// nothing can go stale. The only file served without a hash is index.html —
// and it is served with `Cache-Control: no-cache` (see SpaNocacheMiddleware),
// so a normal refresh always fetches the new shell, which references the new
// hashed bundle. The hashed assets themselves get an immutable Cache-Control
// from WhiteNoise postprocess.
//
// `base` must match where WhiteNoise serves the files: STATIC_URL is
// 'static/' and the build lands in the app's static/dist/, so the public
// prefix is /static/dist/. Without it Vite emits root-absolute URLs
// (/assets/...png) for imported images, which 404 in production and fall
// through to the SPA's index.html (a 200 with the wrong content type) —
// i.e. blank images.
export default defineConfig({
  base: '/static/dist/',
  plugins: [react()],
  server: {
    proxy: {
      // In development the SPA runs on :5173 and proxies the API to the
      // Django dev server on :8000, so there is no CORS to deal with.
      '/api': 'http://localhost:8000',
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
  },
  build: {
    outDir: '../backend/pokedex/static/dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        // [hash] = content hash → a unique filename per build (cache-busting).
        entryFileNames: 'assets/index-[hash].js',
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash][extname]',
      },
    },
  },
});
