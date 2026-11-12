import { useEffect } from 'react';
import { useRouteError } from 'react-router-dom';
import { isStaleChunkError, reloadOnce } from '../lib/staleChunk';

/**
 * 화면을 그리다 난 오류를 라우터 기본 화면("Unexpected Application Error!") 대신 보여 준다.
 * 재배포로 옛 파일이 사라진 경우(3D 보기 등)는 한 번 새로고침하고, 그래도 안 되면 새로고침 안내를 남긴다.
 */
export function AppError() {
  const error = useRouteError();
  const stale = isStaleChunkError(error);

  useEffect(() => {
    if (stale) reloadOnce();
    else console.error(error);
  }, [stale, error]);

  return (
    <div className="state-box error app-error" role="alert">
      <b>{stale ? '새 버전이 배포됐어요' : '화면을 그리다 문제가 생겼어요'}</b>
      <p>
        {stale
          ? '열어 둔 화면이 예전 버전이라 일부 기능을 불러오지 못했어요. 새로고침하면 바로 쓸 수 있어요.'
          : '새로고침해도 계속되면 담당자에게 알려 주세요.'}
      </p>
      <div className="app-error-actions">
        <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
          새로고침
        </button>
        <a className="btn" href="/">
          처음 화면으로
        </a>
      </div>
    </div>
  );
}
