import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { DetectPracticeNotice, DetectPracticeResult } from './DetectPractice';

const render = (node: React.ReactNode) => renderToStaticMarkup(<MemoryRouter>{node}</MemoryRouter>);

describe('탐지 시험 연습(목업) 표시 (LR-10)', () => {
  it('안내는 목업 결과임을 밝히고 실시간 탐지 화면(/live)으로 보낸다', () => {
    const html = render(<DetectPracticeNotice />);
    expect(html).toContain('연습(목업) 결과');
    expect(html).toContain('href="/live"');
  });

  it('결과 카드는 실제 자리와 맞는지 묻지 않고 /live 로 안내한다', () => {
    const html = render(<DetectPracticeResult />);
    expect(html).not.toContain('맞아요');
    expect(html).toContain('href="/live"');
  });
});
