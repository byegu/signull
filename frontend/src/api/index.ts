import type { Api } from './client';
import { httpApi } from './http';
import { mockApi } from './mock';

/** 기본은 목업. 백엔드를 붙일 때 frontend/.env.local 에 VITE_USE_MOCK=false */
export const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false';

export const api: Api = USE_MOCK ? mockApi : httpApi;

export * from './types';
export type { ProfileInput, Unsubscribe } from './client';
