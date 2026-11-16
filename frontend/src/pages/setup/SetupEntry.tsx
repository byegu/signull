import { Navigate } from 'react-router-dom';
import { proctorHome } from '../../api/proctorHome';
import { Page } from '../../components/Shell';
import { SETUP_STEP_PATH, setupProgress } from '../../lib/setupProgress';
import { useAsync } from '../../lib/useAsync';
import { ErrorState } from '../../components/ui';

/**
 * 사이드바 "고사실" 입구. 등록 전이면 남은 등록 단계(01 영상·02 배치)로,
 * 등록을 마쳤으면 배치 편집으로 보낸다. 시험 준비(03~05)는 홈에서 이어서 진행한다.
 */
export function SetupEntry() {
  // 홈과 같은 자료를 읽어 서버 계정은 서버 배치 기준으로 보낸다
  const home = useAsync(proctorHome);
  if (home.error) return <Page crumbs={['감독관', '고사실']}><ErrorState message={home.error} onRetry={home.reload} /></Page>;
  if (!home.data) return <Page crumbs={['감독관', '고사실']}><p className="muted">불러오는 중…</p></Page>;
  const { nextRegistration } = setupProgress(home.data.steps);
  return <Navigate to={nextRegistration ? SETUP_STEP_PATH[nextRegistration.key] : '/setup/layout'} replace />;
}
