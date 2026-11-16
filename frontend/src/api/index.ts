import type { Api } from './client';
import { mockApi } from './mock';
import { serverApi } from './server';

/** 기본은 목업. frontend/.env.local 에 VITE_USE_MOCK=false 면 서버(service-api)만 쓴다 (api/server.ts) */
export const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false';

export const api: Api = USE_MOCK ? mockApi : serverApi;

export * from './types';
export type { ProfileInput, Unsubscribe } from './client';
