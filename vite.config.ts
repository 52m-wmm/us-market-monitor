import { defineConfig } from 'vite';
export default defineConfig({ publicDir: false, envDir: false, server: { host: '127.0.0.1', proxy: { '/api': 'http://127.0.0.1:8787' }, fs: { strict: true, deny: ['.env', '.env.*', '.dev.vars*', '**/.git/**', '**/data/**', '**/.wrangler/**'] } } });
