/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { sensorAgentZipPlugin } from './sensor-agent-zip';

export default defineConfig(({ mode }) => {
  // Windows 소켓 오류로 BE 를 ::1 에 띄웠으면 .env.local 에 SERVICE_API_PROXY=http://[::1]:8080 (docs/backend-bootstrap.md)
  const service = loadEnv(mode, process.cwd(), '').SERVICE_API_PROXY || 'http://127.0.0.1:8080';
  return {
    // 센서 연결 화면의 '노트북 프로그램 받기' (infra/sensor-forwarder → /downloads/signull-sensor.zip)
    plugins: [react(), sensorAgentZipPlugin()],
    server: {
      port: 5173,
      // /api/v1 은 service-api(bootRun 8080). 나머지 /api 는 아직 합의 전 초안 경로(api/http.ts).
      // Windows 에서 localhost 가 ::1 로 풀리는 문제 때문에 127.0.0.1
      proxy: { '/api/v1': service, '/api': 'http://127.0.0.1:8000' },
    },
    // Three.js(3D 보기)는 처음 열 때만 불러오는 별도 파일이라 600KB 까지 허용
    build: { chunkSizeWarningLimit: 600 },
    // npm run coverage → coverage/ (text-summary 는 CI 커버리지 % 추출, cobertura 는 GitLab MR 표시용)
    test: {
      // 3D 화면(Three.js)은 jsdom 에서 그려지지 않아 단위 테스트 대신 브라우저 캡처로 확인한다. 커버리지 계산에서 뺀다 (S15P31B104-212)
      coverage: { provider: 'v8', include: ['src/**/*.{ts,tsx}'], exclude: ['src/components/Room3D.tsx'], reporter: ['text-summary', 'html', 'lcov', 'cobertura'] },
    },
  };
});
