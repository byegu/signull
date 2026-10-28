import { Page } from '../../components/Shell';
import { EmptyState } from '../../components/ui';

/** 시험장 본부 화면 자리. 각 화면(C-01·C-02·D-02)을 만들면 이 페이지를 바꾼다 */
export function HqPlaceholderPage({ title, figma }: { title: string; figma: string }) {
  return (
    <Page crumbs={['시험장 본부', title]}>
      <div className="page-head">
        <div>
          <p className="eyebrow">{figma}</p>
          <h1>{title}</h1>
        </div>
      </div>
      <div className="card">
        <EmptyState title="준비 중인 화면이에요" description="본부 API 계약이 정해지면 이 자리에 화면이 들어가요." />
      </div>
    </Page>
  );
}
