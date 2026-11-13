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

      // ESLint 도입 시점에 이미 있던 코드에서 걸리는 규칙들.
      // 기존 화면을 고치지 않고 들여오려고 일단 경고로 둔다. 정리하고 나면 'error' 로 올린다. (S15P31B104-210)
      // 그때까지 새 경고가 늘지 않게 package.json 의 lint 에 --max-warnings 46 상한을 둔다.
      'react-refresh/only-export-components': 'warn',
      'react-hooks/refs': 'warn',
      'react-hooks/set-state-in-effect': 'warn',
      'react-hooks/purity': 'warn',
      'preserve-caught-error': 'warn',
      'no-irregular-whitespace': 'warn',
      'no-useless-assignment': 'warn',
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
