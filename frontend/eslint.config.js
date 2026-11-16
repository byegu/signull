// 반드시 맨 앞에서 불러온다: typescript-eslint 가 `typescript` 를 읽기 전에 TS 6 API 로 연결해 둔다.
import './eslint.ts6-bridge.js';

import js from '@eslint/js';
import { defineConfig, globalIgnores } from 'eslint/config';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';
import tseslint from 'typescript-eslint';

export default defineConfig([
  globalIgnores(['dist', 'coverage']),
  {
    files: ['**/*.{js,ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
    rules: {
      // `_` 로 시작하는 이름은 "일부러 안 쓰는 값" (팀 관례, tsconfig noUnused* 와 같은 기준)
      '@typescript-eslint/no-unused-vars': [
        'error',
        {
          argsIgnorePattern: '^_',
          varsIgnorePattern: '^_',
          caughtErrorsIgnorePattern: '^_',
          ignoreRestSiblings: true,
        },
      ],

      // 훅 의존성 누락도 오류로 본다 (recommended 기본값은 warn).
      'react-hooks/exhaustive-deps': 'error',

      // ESLint 도입 시점에 기존 코드에 있던 위반은 eslint-suppressions.json 에 파일·규칙별 개수로 기록해 두었다.
      // - 그 개수를 넘는 새 위반은 바로 오류가 난다.
      // - 기존 위반을 고치면 `npm run lint:prune` 으로 기록을 줄인다 (줄이지 않으면 lint 가 실패한다).
      // 기록이 비면 정리 끝 (S15P31B104-210).
    },
  },
  {
    // 테스트 파일은 컴포넌트가 아니므로 React 컴포넌트 규칙을 끈다
    files: ['**/*.test.{ts,tsx}'],
    rules: {
      'react-hooks/globals': 'off',
      'react-refresh/only-export-components': 'off',
    },
  },
  {
    // 설정·스크립트 파일은 Node 에서 돈다
    files: ['*.{js,ts}'],
    languageOptions: { globals: globals.node },
  },
]);
