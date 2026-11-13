// ESLint 실행 중에만 `typescript` 를 TS 6 API(@typescript/typescript6)로 돌려준다.
//
// 왜 필요한가
// - 이 프로젝트는 TypeScript 7(네이티브 컴파일러)로 빌드·타입체크한다.
// - TS 7 패키지는 예전 JS API(ts.createSourceFile 등)를 내보내지 않는데,
//   typescript-eslint 파서는 아직 그 API로 TS 코드를 읽는다 (지원 범위 TS <6.1).
// - 그래서 ESLint 프로세스 안에서만 `require('typescript')` 를 TS 6 API 패키지로 바꿔 준다.
//   `npm run build`·`npm run typecheck` 는 이 파일을 거치지 않으므로 계속 TS 7 을 쓴다.
//
// typescript-eslint 가 TS 7 을 정식 지원하면 이 파일과 package.json 의 overrides,
// @typescript/typescript6 의존성을 지우면 된다. (S15P31B104-211)
//
// Node 22.15+ / 23.5+ 에서만 동작한다 (module.registerHooks). package.json engines 와 같은 기준.
import * as nodeModule from 'node:module';

const { registerHooks } = nodeModule;
if (typeof registerHooks !== 'function') {
  throw new Error(
    `npm run lint 는 Node 22.15 이상이 필요합니다 (현재 ${process.version}). ` +
      'module.registerHooks 가 없어 TS 6 API 연결(eslint.ts6-bridge.js)을 할 수 없습니다.',
  );
}

// typescript-eslint 와 그 의존성(@typescript-eslint/*, typescript-eslint, ts-api-utils)이 부를 때만 바꾼다.
// 나중에 `typescript` 를 직접 읽는 다른 플러그인이 들어와도 그쪽은 원래 패키지를 받는다.
const TS_ESLINT = /[\\/]node_modules[\\/](@typescript-eslint|typescript-eslint|ts-api-utils)[\\/]/;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'typescript' && TS_ESLINT.test(decodeURIComponent(context.parentURL ?? ''))) {
      return nextResolve('@typescript/typescript6', context);
    }
    return nextResolve(specifier, context);
  },
});
