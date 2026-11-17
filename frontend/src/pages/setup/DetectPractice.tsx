import { Link } from 'react-router-dom';

/**
 * 탐지 시험 연습(목업) 안내 (LR-10).
 * 서비스 API 모드(VITE_SERVICE_API=true)에서도 탐지 시험은 서버 기능이 없어(501) 목업 api 가 무작위 좌석을 돌려준다.
 * 이 결과가 실측처럼 보이지 않도록 화면 위에 연습임을 밝히고 실측 확인 화면(/live)으로 안내한다.
 */
export function DetectPracticeNotice() {
  return (
    <div className="notice detection-practice" role="note">
      <b className="badge badge-gray">연습</b>
      <p style={{ margin: 0 }}>
        이 화면의 탐지 시험은 <strong>연습(목업) 결과</strong>예요. 실제 센서 신호와 상관없이 임의 좌석을 보여 줘요.
        실측 결과는 <Link to="/live">실시간 탐지 화면</Link>에서 확인해 주세요.
      </p>
    </div>
  );
}

/** 연습 모드의 결과 카드 안내. 무작위 결과라 실제 자리와 맞는지 묻지 않고 실시간 탐지 화면으로 보낸다 */
export function DetectPracticeResult() {
  return (
    <>
      <p className="detection-question">연습(목업) 결과라 실제로 둔 자리와 비교하지 않아요.</p>
      <p className="detection-hint">실측은 시험 기기를 둔 채 실시간 탐지 화면에서 확인해 주세요.</p>
      <div className="detection-card-actions">
        <Link to="/live" className="btn btn-primary">실시간 탐지에서 확인</Link>
      </div>
    </>
  );
}
