import { afterEach, expect, it, vi } from 'vitest';
import { pollLatest } from './pollLatest';

afterEach(() => vi.useRealTimers());
it('늦은 이전 응답이 수동 갱신 결과를 덮어쓰지 않는다', async () => {
  vi.useFakeTimers();
  const pending: ((value: string) => void)[] = [];
  const received: string[] = [];
  const poller = pollLatest(() => new Promise<string>(resolve => pending.push(resolve)), v => received.push(v), () => {});
  poller.refresh();
  pending[1]('new'); await Promise.resolve();
  pending[0]('old'); await Promise.resolve();
  expect(received).toEqual(['new']);
  poller.stop();
});
it('중지 후 응답과 다음 주기를 반영하지 않는다', async () => {
  vi.useFakeTimers();
  let resolve!: (value: string) => void;
  const success = vi.fn();
  const load = vi.fn(() => new Promise<string>(r => { resolve = r; }));
  const poller = pollLatest(load, success, () => {});
  poller.stop(); resolve('late');
  await vi.advanceTimersByTimeAsync(15000);
  expect(success).not.toHaveBeenCalled();
  expect(load).toHaveBeenCalledTimes(1);
});
it('숨긴 화면에서는 자동 조회를 쉬고 실패 다음 주기에 복구한다', async () => {
  vi.useFakeTimers(); let visible = false;
  const load = vi.fn().mockRejectedValueOnce(new Error('연결 실패')).mockResolvedValue('restored');
  const success = vi.fn(); const error = vi.fn();
  const poller = pollLatest(load, success, error, { visible: () => visible });
  await vi.advanceTimersByTimeAsync(10000);
  expect(load).toHaveBeenCalledTimes(1); expect(error).toHaveBeenCalledOnce();
  visible = true;
  await vi.advanceTimersByTimeAsync(5000);
  expect(success).toHaveBeenCalledWith('restored');
  poller.stop();
});
