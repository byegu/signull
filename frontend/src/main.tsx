import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './index.css';
// 앱 전체 글자 크기 단계. 화면별 규칙을 마지막에 덮어쓴다 (S15P31B104-194)
import './styles/typeScale.css';
// 본부 화면 바깥 틀·카드·버튼을 대시보드 모양으로 통일 (S15P31B104-194)
import './styles/hqUnify.css';
// 앱 전체 버튼 모양(모서리·높이·글자) 통일. 화면별 버튼 규칙을 마지막에 덮어쓴다 (S15P31B104-200)
import './styles/buttons.css';
import { reloadOnce } from './lib/staleChunk';

// 재배포로 옛 파일(예: 3D 보기)이 사라졌으면 한 번 새로고침해 새 파일을 받는다.
// 기본 동작(오류 던지기)은 그대로 둬서, 새로고침을 못 하면 라우터 오류 화면(AppError)이 안내한다
window.addEventListener('vite:preloadError', () => {
  reloadOnce();
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
