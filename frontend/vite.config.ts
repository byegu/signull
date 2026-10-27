import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // 실제 백엔드를 붙일 때(VITE_USE_MOCK=false) 쓰는 프록시. Windows 에서 localhost 가 ::1 로 풀리는 문제 때문에 127.0.0.1
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
});
