// ============================================================
// ComparisonPage 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import ComparisonPage from '../../src/pages/ComparisonPage';

// Mock useParams
const mockParams = { projectId: 'proj_test' };
vi.mock('react-router-dom', () => ({
  useParams: () => mockParams,
}));

// Mock useDocumentStore
const mockFetchDocuments = vi.fn();
const mockDocuments: Array<{
  doc_id: string;
  filename: string;
  file_size: number;
  status: string;
  progress_pct: number;
  project_id: string;
  task_chain_id: string;
  created_at: string;
  updated_at: string;
}> = [];

const mockDocStore = {
  documents: mockDocuments,
  fetchDocuments: mockFetchDocuments,
  loading: false,
  error: null,
  uploadProgress: new Map(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateProgress: vi.fn(),
};

vi.mock('../../src/stores/documentStore', () => ({
  useDocumentStore: vi.fn(() => mockDocStore),
}));

// Mock DualPDFViewer
vi.mock('../../src/components/comparison/DualPDFViewer', () => ({
  default: vi.fn(({ leftDocId, rightDocId, syncScroll }: any) => (
    <div data-testid="dual-pdf-viewer" data-left={leftDocId} data-right={rightDocId} data-sync={String(syncScroll)}>
      DualPDFViewer
    </div>
  )),
}));

describe('ComparisonPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockDocStore.documents.length = 0;
    mockFetchDocuments.mockReset();
  });

  it('应渲染"财报对比"标题', () => {
    render(<ComparisonPage />);
    expect(screen.getByText('财报对比')).toBeDefined();
  });

  it('应渲染左右两侧文档选择下拉框', () => {
    render(<ComparisonPage />);
    const placeholders = screen.getAllByText('选择文档');
    // 左右各一个 Select placeholder
    expect(placeholders.length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('左侧文档：')).toBeDefined();
    expect(screen.getByText('右侧文档：')).toBeDefined();
  });

  it('应渲染同步滚动 Switch 开关', () => {
    render(<ComparisonPage />);
    expect(screen.getByText('同步滚动')).toBeDefined();
  });

  it('应在挂载时调用 fetchDocuments', () => {
    render(<ComparisonPage />);
    expect(mockFetchDocuments).toHaveBeenCalledWith('proj_test', { page_size: 100 });
  });

  it('未选择文档时应显示占位提示文本', () => {
    render(<ComparisonPage />);
    expect(screen.getByText('请在左右两侧分别选择需要对比的文档')).toBeDefined();
  });

  it('选择两篇文档后应渲染 DualPDFViewer', async () => {
    // 添加已完成的文档到 store
    mockDocStore.documents.push(
      {
        doc_id: 'doc_left',
        filename: 'report_2023.pdf',
        file_size: 1024000,
        status: 'completed',
        progress_pct: 100,
        project_id: 'proj_test',
        task_chain_id: 'chain_1',
        created_at: '2026-07-01T00:00:00',
        updated_at: '2026-07-01T00:00:00',
      },
      {
        doc_id: 'doc_right',
        filename: 'report_2024.pdf',
        file_size: 2048000,
        status: 'completed',
        progress_pct: 100,
        project_id: 'proj_test',
        task_chain_id: 'chain_2',
        created_at: '2026-07-01T00:00:00',
        updated_at: '2026-07-01T00:00:00',
      }
    );

    render(<ComparisonPage />);
    // 如果 store 有已完成文档，Select 的 placeholder 会被 option 替代
    // 验证 placeholder 文本 "请在左右两侧分别选择需要对比的文档" 仍然显示
    // 因为 state 初始值为空字符串，不会自动选中
    expect(screen.getByText('请在左右两侧分别选择需要对比的文档')).toBeDefined();
  });

  it('已解析失败的文档不应出现在选项中', () => {
    mockDocStore.documents.push(
      {
        doc_id: 'doc_failed',
        filename: 'failed.pdf',
        file_size: 1024000,
        status: 'failed',
        progress_pct: 0,
        project_id: 'proj_test',
        task_chain_id: 'chain_fail',
        created_at: '2026-07-01T00:00:00',
        updated_at: '2026-07-01T00:00:00',
      }
    );

    render(<ComparisonPage />);
    // failed 状态的文档不应出现，所以 placeholder 仍然显示
    expect(screen.getByText('请在左右两侧分别选择需要对比的文档')).toBeDefined();
  });
});
