import { describe, expect, it } from 'vitest';
import { ObjectUrls, ROOM_MAX_M, ROOM_MIN_M, roomSizeError } from './inputs';

describe('roomSizeError', () => {
  it('비우면 영상으로 추정하므로 통과', () => {
    expect(roomSizeError(null, null)).toBeNull();
  });

  it('3~30 m 안이면 통과 (경계 포함)', () => {
    expect(roomSizeError(ROOM_MIN_M, ROOM_MAX_M)).toBeNull();
    expect(roomSizeError(9.5, 7.2)).toBeNull();
  });

  it('범위를 넘으면 저장 단계와 같은 3~30 m 안내', () => {
    for (const [w, d] of [
      [1000, 1000],
      [2.5, 8],
      [9, 30.5],
    ]) {
      expect(roomSizeError(w, d)).toBe('가로·세로는 3~30 m 로 넣어 주세요');
    }
  });

  it('하나만 넣으면 둘 다 넣으라고 안내', () => {
    expect(roomSizeError(9, null)).toMatch('둘 다');
  });
});

describe('ObjectUrls', () => {
  const bag = () => {
    const revoked: string[] = [];
    let n = 0;
    const urls = new ObjectUrls(
      () => `blob:${++n}`,
      (u) => revoked.push(u),
    );
    return { urls, revoked };
  };

  it('영상을 바꾸면 이전 영상·썸네일 주소를 바로 놓고 새 주소는 남긴다', () => {
    const { urls, revoked } = bag();
    const video = urls.add(new Blob());
    const thumbs = [urls.add(new Blob()), urls.add(new Blob())];
    urls.revoke(video, ...thumbs);
    const next = urls.add(new Blob());
    expect(revoked).toEqual([video, ...thumbs]);
    expect(urls.size).toBe(1);
    urls.revokeAll();
    expect(revoked).toEqual([video, ...thumbs, next]);
    expect(urls.size).toBe(0);
  });

  it('없는 주소·이미 놓은 주소는 다시 놓지 않는다', () => {
    const { urls, revoked } = bag();
    const u = urls.add(new Blob());
    urls.revoke(undefined, 'blob:other', u, u);
    urls.revokeAll();
    expect(revoked).toEqual([u]);
  });
});
