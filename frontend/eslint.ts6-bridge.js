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
// @typescript/typescript6 의존성을 지우면 된다.
import { registerHooks } from 'node:module';

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === 'typescript') {
      return nextResolve('@typescript/typescript6', context);
    }
    return nextResolve(specifier, context);
  },
});
