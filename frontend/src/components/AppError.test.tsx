import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { createStaticHandler, createStaticRouter, StaticRouterProvider } from 'react-router-dom';
import { AppError } from './AppError';

/** 화면을 그리다 error 가 나면 라우터가 errorElement(AppError)를 그리는 모습 */
async function renderWith(error: Error) {
  const routes = [{ path: '/', errorElement: <AppError />, loader: () => { throw error; }, element: <p>정상</p> }];
  const handler = createStaticHandler(routes);
  const context = await handler.query(new Request('http://localhost/'));
  if (context instanceof Response) throw new Error('unexpected redirect');
  return renderToStaticMarkup(<StaticRouterProvider router={createStaticRouter(handler.dataRoutes, context)} context={context} />);
}

describe('라우터 오류 화면', () => {
  it('재배포로 옛 3D 파일이 사라졌으면 새 버전 안내와 새로고침 버튼', async () => {
    const html = await renderWith(new TypeError('Failed to fetch dynamically imported module: https://x/assets/Room3D-ab12.js'));
    expect(html).toContain('새 버전이 배포됐어요');
    expect(html).toContain('새로고침');
    expect(html).not.toContain('Unexpected Application Error');
  });
  it('다른 오류는 일반 안내', async () => {
    const html = await renderWith(new Error('boom'));
    expect(html).toContain('화면을 그리다 문제가 생겼어요');
    expect(html).not.toContain('새 버전');
  });
});
