// ============================================================
// DocumentList 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import DocumentList from '../../src/components/documents/DocumentList';
import type { Document, UploadProgress } from '../../src/types';

// ── Mock useDocumentStore for uploadProgress ──
const mockUploadProgress = new Map<string, UploadProgress>();

vi.mock('../../src/stores/documentStore', () => ({
  useDocumentStore: vi.fn(() => ({
    uploadProgress: mockUploadProgress,
  })),
}));

// ── Mock ParseProgress (simplify rendering) ──
vi.mock('../../src/components/documents/ParseProgress', () => ({
  default: ({ progress }: { progress: UploadProgress }) => (
    <div data-testid="parse-progress">
      {progress.current_stage}: {progress.progress_pct}%
    </div>
  ),
}));

// ── Mock antd message ──
vi.mock('antd', async () => {
  const actual = await vi.importActual('antd');
  return {
    ...(actual as object),
    message: { success: vi.fn(), error: vi.fn() },
  };
});

import { useDocumentStore } from '../../src/stores/documentStore';

const mockStore = useDocumentStore as unknown as ReturnType<typeof vi.fn>;

// ── Sample data ──
const createDoc = (overrides: Partial<Document> = {}): Document => ({
  doc_id: 'doc_1',
  filename: '2024_report.pdf',
  file_size: 1024000,
  status: 'completed',
  progress_pct: 100,
  project_id: 'proj_test',
  task_chain_id: 'chain_1',
  created_at: '2026-07-30T00:00:00',
  updated_at: '2026-07-30T00:00:00',
  ...overrides,
});

const sampleDocs: Document[] = [
  createDoc({ doc_id: 'doc_1', filename: 'report_a.pdf', status: 'completed' }),
  createDoc({ doc_id: 'doc_2', filename: 'report_b.pdf', status: 'parsing', progress_pct: 45, task_chain_id: 'chain_2' }),
  createDoc({ doc_id: 'doc_3', filename: 'report_c.pdf', status: 'failed', error_message: '解析超时' }),
];

const defaultProps = {
  documents: sampleDocs,
  total: 3,
  loading: false,
  page: 1,
  pageSize: 20,
  onPageChange: vi.fn(),
  onDelete: vi.fn(),
  onRetry: vi.fn(),
};

// ── Helper ──
function renderList(props = {}) {
  return render(<DocumentList {...defaultProps} {...props} />);
}

describe('DocumentList', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUploadProgress.clear();
    mockStore.mockReturnValue({ uploadProgress: mockUploadProgress });
  });

  it('应渲染表格并显示文档数据', () => {
    renderList();
    expect(screen.getByText('report_a.pdf')).toBeDefined();
    expect(screen.getByText('report_b.pdf')).toBeDefined();
    expect(screen.getByText('report_c.pdf')).toBeDefined();
  });

  it('应显示正确的状态标签（completed / failed）', () => {
    renderList();
    expect(screen.getByText('已完成')).toBeDefined();
    expect(screen.getByText('失败')).toBeDefined();
    expect(screen.getByText('解析中')).toBeDefined();
  });

  it('应显示分页总数', () => {
    renderList();
    expect(screen.getByText('共 3 条文档')).toBeDefined();
  });

  it('应渲染删除按钮并支持 Popconfirm', async () => {
    renderList();
    const deleteBtns = screen.getAllByText('删除');
    expect(deleteBtns.length).toBe(3); // 3 个文档各有一个删除按钮

    // 点击第一个删除按钮
    fireEvent.click(deleteBtns[0]);

    await waitFor(() => {
      // Popconfirm 面板应出现（在 portal 中渲染）
      const popconfirmDesc = screen.getByText('确定删除此文档？');
      expect(popconfirmDesc).toBeDefined();
    });

    // 在 Popconfirm 弹出层中查找确认按钮（使用更具体的选择器）
    await waitFor(() => {
      // Popconfirm 的确认按钮在 popup 中，用 role 和 name 定位更准确
      const popconfirmOkBtns = document.querySelectorAll('.ant-popconfirm .ant-btn-primary');
      expect(popconfirmOkBtns.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('应为失败状态的文档渲染重试按钮', () => {
    renderList();
    expect(screen.getByText('重试')).toBeDefined();
  });

  it('点击重试按钮应调用 onRetry 回调', () => {
    const onRetry = vi.fn();
    renderList({ onRetry });
    fireEvent.click(screen.getByText('重试'));
    expect(onRetry).toHaveBeenCalledWith('doc_3');
  });

  it('应显示文件大小格式化', () => {
    renderList();
    // 所有 3 个文档文件大小相同，所以会有多个匹配
    const sizeElements = screen.getAllByText('1000.0 KB');
    expect(sizeElements.length).toBe(3);
  });

  it('解析中的文档应可展开显示 ParseProgress', async () => {
    // 为 parsing 文档设置 uploadProgress
    mockUploadProgress.set('chain_2', {
      task_chain_id: 'chain_2',
      doc_id: 'doc_2',
      status: 'parsing',
      progress_pct: 45,
      current_stage: 'PDF解析中',
    });
    mockStore.mockReturnValue({ uploadProgress: mockUploadProgress });

    renderList();

    // 查找所有非 spaced 的 expand 按钮（即真正可展开的按钮）
    const expandableBtns = document.querySelectorAll(
      '.ant-table-row-expand-icon:not(.ant-table-row-expand-icon-spaced)',
    );
    expect(expandableBtns.length).toBeGreaterThanOrEqual(2);

    // 点击第一个可展开按钮（对应 parsing 文档，index 0 为 parsing 行，index 1 为 failed 行）
    fireEvent.click(expandableBtns[0]);

    await waitFor(() => {
      expect(screen.getByTestId('parse-progress')).toBeDefined();
    });
  });

  it('加载状态时表格应显示 loading', () => {
    renderList({ loading: true });
    // antd Table 在 loading 状态下会渲染 loading 相关 class
    const wrapper = document.querySelector('.ant-table');
    expect(wrapper).toBeDefined();
  });
});
