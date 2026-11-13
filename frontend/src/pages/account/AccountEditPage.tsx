import { ServerAccountPage } from './ServerAccountPage';

/** 직접 수정 주소로 들어와도 서버 계정은 수정 폼 없이 내 정보를 보여 준다 */
export function AccountEditPage() {
  return <ServerAccountPage editing />;
}
