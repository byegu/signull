import { Link } from 'react-router-dom';
import { loadProctorWorkspace } from '../api/service';
import { Page } from '../components/Shell';
import { FloorPlan, layoutPlanProps } from '../components/FloorPlan';
import { ErrorState } from '../components/ui';
import { useAsync } from '../lib/useAsync';
import '../pages/onboarding.css';
export function ServerProctorHome() {
  const query = useAsync(loadProctorWorkspace); const data = query.data;
  return <Page crumbs={['감독관', '홈']} className="proctors-page"><header><h1>배정된 고사실</h1><p>본부가 승인한 실제 시험과 고사실입니다.</p></header>{query.error ? <ErrorState message={query.error} onRetry={query.reload} /> : !data ? <p role="status">배정을 확인하는 중…</p> : <><section className="card"><h2>{data.exam.name}</h2><p>{data.proctorName} 님</p><div className="proctor-list">{data.assignedRooms.map(room => <article className="proctor-registration" key={room.roomId}><h3>{room.name}</h3><p>{room.layoutVersion > 0 ? `배치 v${room.layoutVersion}` : '배치 미등록'}</p><div className="onboarding-actions"><Link className="btn btn-primary" to={`/setup/layout?room=${encodeURIComponent(room.roomId)}`}>{room.name} 배치 편집</Link><Link className="btn" to={`/setup/room?room=${encodeURIComponent(room.roomId)}`}>{room.name} 영상 등록</Link></div></article>)}</div><div className="onboarding-actions"><button className="btn" onClick={() => void query.reload()}>배정 새로고침</button></div></section>{data.layout && data.room && <section className="card"><h2>{data.room.name} · 저장된 배치</h2><FloorPlan widthM={data.room.widthM} depthM={data.room.depthM} {...layoutPlanProps(data.layout)} seats={data.layout.seats} zones={data.layout.zones} /></section>}<section className="card"><h2>이용 가능한 기능</h2><p>배치 조회·좌석 편집·영상 등록 결과 저장을 사용할 수 있어요. 센서 연결·구역 지정·기준선 측정·탐지 시험은 아직 서버와 연동되지 않았습니다.</p></section></>}</Page>;
}
export function ManagedFeatureUnavailable() {
  return <Page crumbs={['감독관', '이용 안내']}><h1>아직 서버와 연동되지 않은 기능이에요</h1><p>현재 실제 계정에서는 고사실 배치 편집과 영상 등록을 이용할 수 있어요.</p><Link to="/" className="btn">배정 고사실로 돌아가기</Link></Page>;
}
