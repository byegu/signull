import { Link } from 'react-router-dom';
import { Page } from '../../components/Shell';
import { EmptyState } from '../../components/ui';

/** 서버 계정 본부 대시보드·실시간 탐지는 목업과 같은 화면(HqPages·HqLivePage)을 쓴다. 이 파일에는 리포트 준비 안내만 남는다 */
export function HqServerUnavailable() {
  return <Page crumbs={['본부', '리포트']}><EmptyState title="리포트 연동을 준비하고 있어요" description="실제 서버 계정의 리포트 조회는 아직 연결되지 않았습니다. 고사실 저장 정보는 대시보드에서 확인할 수 있어요." action={<Link className="btn" to="/hq">대시보드로 이동</Link>} /></Page>;
}
