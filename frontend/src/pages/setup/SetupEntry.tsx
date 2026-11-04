import { Navigate } from 'react-router-dom';
import { api } from '../../api';
import { Page } from '../../components/Shell';
import { SETUP_STEPS } from '../../components/Stepper';
import { useAsync } from '../../lib/useAsync';

/**
 * 사이드바 "고사실" 입구. 사전 세팅 중 아직 안 끝난 첫 단계로 보낸다.
 * 기준선은 시험 당일 단계라 빼고, 다 끝났으면 배치 편집으로.
 */
export function SetupEntry() {
  const home = useAsync(() => api.getHome());
  if (home.error) return <Page crumbs={['감독관', '고사실']}><p className="error-text">{home.error}</p></Page>;
  if (!home.data) return <Page crumbs={['감독관', '고사실']}><p className="muted">불러오는 중…</p></Page>;
  const next = home.data.steps.findIndex((s) => s.state !== 'done' && s.key !== 'baseline');
  return <Navigate to={next >= 0 ? SETUP_STEPS[next].path : '/setup/layout'} replace />;
}
