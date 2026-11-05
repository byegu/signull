import { Navigate } from 'react-router-dom';
import { api } from '../../api';
import { Page } from '../../components/Shell';
import { SETUP_STEP_PATH, setupProgress } from '../../lib/setupProgress';
import { useAsync } from '../../lib/useAsync';

/**
 * 사이드바 "고사실" 입구. 등록 전이면 남은 등록 단계(01 영상·02 배치)로,
 * 등록을 마쳤으면 배치 편집으로 보낸다. 시험 준비(03~05)는 홈에서 이어서 진행한다.
 */
export function SetupEntry() {
  const home = useAsync(() => api.getHome());
  if (home.error) return <Page crumbs={['감독관', '고사실']}><p className="error-text">{home.error}</p></Page>;
  if (!home.data) return <Page crumbs={['감독관', '고사실']}><p className="muted">불러오는 중…</p></Page>;
  const { nextRegistration } = setupProgress(home.data.steps);
  return <Navigate to={nextRegistration ? SETUP_STEP_PATH[nextRegistration.key] : '/setup/layout'} replace />;
}
