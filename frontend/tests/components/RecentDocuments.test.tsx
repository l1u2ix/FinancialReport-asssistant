// ============================================================
// RecentDocuments 组件测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import RecentDocuments from '../../src/components/dashboard/RecentDocuments';
import type { Document } from '../../src/types';

// ── Mock 数据 ──
const mockDocuments: Document[] = [
  {
    doc_id: 'doc_1',
    filename: '2025年度财务报告.pdf',
    file_size: 2048000,
    status: 'completed',
    progress_pct: 100,
    project_id: 'proj_1',
    task_chain_id: 'task_1',
    created_at: '2026-07-20T10:30:00Z',
    updated_at: '2026-07-20T10:35:00Z',
  },
  {
    doc_id: 'doc_2',
    filename: '审计报告_Q2.pdf',
    file_size: 1024000,
    status: 'parsing',
    progress_pct: 65,
    project_id: 'proj_1',
    task_chain_id: 'task_2',
    created_at: '2026-07-25T08:00:00Z',
    updated_at: '2026-07-25T08:05:00Z',
  },
  {
    doc_id: 'doc_3',
    filename: '季度营收分析.pdf',
    file_size: 512000,
    status: 'failed',
    progress_pct: 0,
    project_id: 'proj_1',
    task_chain_id: 'task_3',
    created_at: '2026-07-28T14:00:00Z',
    updated_at: '2026-07-28T14:01:00Z',
    error_message: '文件损坏',
  },
];

// ── Tests ──
describe('RecentDocuments', () => {
  let onViewAll: ReturnType<typeof vi.fn>;
  let onDocumentClick: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    vi.clearAllMocks();
    onViewAll = vi.fn();
    onDocumentClick = vi.fn();
  });

  // ── 1. 空列表显示 Empty 组件 ──
  it('文档列表为空时应显示 Empty 占位组件', () => {
    render(
      <RecentDocuments
        documents={[]}
        onViewAll={onViewAll}
        onDocumentClick={onDocumentClick}
      />
    );

    // Empty 组件提示
    expect(screen.getByText('暂无文档')).toBeDefined();

    // 不应有文档名
    expect(screen.queryByText('2025年度财务报告.pdf')).toBeNull();

    // "最近文档"标题
    expect(screen.getByText('最近文档')).toBeDefined();

    // "查看全部"按钮仍存在
    expect(screen.getByText('查看全部')).toBeDefined();
  });

  // ── 2. 渲染文档列表及文件名 ──
  it('应渲染文档列表，显示所有文件名', () => {
    render(
      <RecentDocuments
        documents={mockDocuments}
        onViewAll={onViewAll}
        onDocumentClick={onDocumentClick}
      />
    );

    // 所有文件名应出现
    expect(screen.getByText('2025年度财务报告.pdf')).toBeDefined();
    expect(screen.getByText('审计报告_Q2.pdf')).toBeDefined();
    expect(screen.getByText('季度营收分析.pdf')).toBeDefined();

    // 状态标签应出现
    expect(screen.getByText('已完成')).toBeDefined();
    expect(screen.getByText('解析中')).toBeDefined();
    expect(screen.getByText('失败')).toBeDefined();
  });

  // ── 3. 点击文档名调用 onDocumentClick ──
  it('点击文档文件名应调用 onDocumentClick 并传入 doc_id', () => {
    render(
      <RecentDocuments
        documents={mockDocuments}
        onViewAll={onViewAll}
        onDocumentClick={onDocumentClick}
      />
    );

    // 点击第一份文档的文件名按钮
    const firstDocBtn = screen.getByText('2025年度财务报告.pdf');
    fireEvent.click(firstDocBtn);

    expect(onDocumentClick).toHaveBeenCalledWith('doc_1');
    expect(onDocumentClick).toHaveBeenCalledTimes(1);

    // 点击第二份文档
    const secondDocBtn = screen.getByText('审计报告_Q2.pdf');
    fireEvent.click(secondDocBtn);

    expect(onDocumentClick).toHaveBeenCalledWith('doc_2');
    expect(onDocumentClick).toHaveBeenCalledTimes(2);
  });

  // ── 4. 查看全部按钮调用 onViewAll ──
  it('点击"查看全部"按钮应调用 onViewAll', () => {
    render(
      <RecentDocuments
        documents={mockDocuments}
        onViewAll={onViewAll}
        onDocumentClick={onDocumentClick}
      />
    );

    const viewAllBtn = screen.getByText('查看全部');
    fireEvent.click(viewAllBtn);

    expect(onViewAll).toHaveBeenCalledTimes(1);
  });

  // ── 5. onDocumentClick 为可选，不传入时点击不报错 ──
  it('onDocumentClick 未传入时点击文档不应报错', () => {
    render(
      <RecentDocuments
        documents={mockDocuments}
        onViewAll={onViewAll}
      />
    );

    // 点击文档名，不应抛出错误
    const docBtn = screen.getByText('2025年度财务报告.pdf');
    expect(() => fireEvent.click(docBtn)).not.toThrow();
  });

  // ── 6. 文档状态标签颜色正确 ──
  it('应正确显示不同状态的文档标签', () => {
    render(
      <RecentDocuments
        documents={mockDocuments}
        onViewAll={onViewAll}
      />
    );

    // completed -> "已完成" tag
    const completedTag = screen.getByText('已完成');
    expect(completedTag).toBeDefined();

    // parsing -> "解析中" tag
    const parsingTag = screen.getByText('解析中');
    expect(parsingTag).toBeDefined();

    // failed -> "失败" tag
    const failedTag = screen.getByText('失败');
    expect(failedTag).toBeDefined();
  });
});
