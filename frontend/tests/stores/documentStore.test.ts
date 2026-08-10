// ============================================================
// documentStore 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useDocumentStore } from '../../src/stores/documentStore';

vi.mock('../../src/services/documentApi', () => ({
  documentApi: {
    getDocuments: vi.fn(),
    uploadDocument: vi.fn(),
    deleteDocument: vi.fn(),
    getDocumentStatus: vi.fn(),
    getDocumentFileUrl: vi.fn(),
  },
}));

vi.mock('antd', () => ({
  message: { success: vi.fn(), error: vi.fn() },
}));

import { documentApi } from '../../src/services/documentApi';

describe('documentStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useDocumentStore.setState({
      documents: [],
      total: 0,
      loading: false,
      error: null,
      uploadProgress: new Map(),
    });
  });

  const sampleDoc = {
    doc_id: 'doc_1',
    filename: '2024_report.pdf',
    file_size: 1024000,
    status: 'completed' as const,
    progress_pct: 100,
    project_id: 'proj_1',
    task_chain_id: 'chain_1',
    created_at: '2026-07-30T00:00:00',
    updated_at: '2026-07-30T00:00:00',
  };

  it('fetchDocuments 获取文档列表成功', async () => {
    (documentApi.getDocuments as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [sampleDoc],
      total: 1,
      page: 1,
      page_size: 20,
    });

    await useDocumentStore.getState().fetchDocuments('proj_1');

    const state = useDocumentStore.getState();
    expect(state.documents).toHaveLength(1);
    expect(state.documents[0].doc_id).toBe('doc_1');
    expect(state.total).toBe(1);
  });

  it('uploadDocument 上传成功应初始化进度', async () => {
    (documentApi.uploadDocument as ReturnType<typeof vi.fn>).mockResolvedValue({
      doc_id: 'doc_new',
      task_chain_id: 'chain_new',
      fingerprint: 'fp',
      status: 'queued',
    });

    const file = new File([''], 'test.pdf', { type: 'application/pdf' });
    await useDocumentStore.getState().uploadDocument(file, 'proj_1');

    const state = useDocumentStore.getState();
    expect(state.uploadProgress.has('chain_new')).toBe(true);
    const progress = state.uploadProgress.get('chain_new');
    expect(progress?.doc_id).toBe('doc_new');
    expect(progress?.status).toBe('uploaded');
  });

  it('deleteDocument 成功应从列表移除', async () => {
    useDocumentStore.setState({ documents: [sampleDoc] });
    (documentApi.deleteDocument as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: 'soft_deleted',
      doc_id: 'doc_1',
    });

    await useDocumentStore.getState().deleteDocument('doc_1');

    const state = useDocumentStore.getState();
    expect(state.documents).toHaveLength(0);
  });

  it('updateProgress 应更新进度 Map 和文档列表', () => {
    useDocumentStore.setState({ documents: [sampleDoc] });

    const progress = {
      task_chain_id: 'chain_1',
      doc_id: 'doc_1',
      status: 'parsing' as const,
      progress_pct: 50,
      current_stage: '切片中',
    };

    useDocumentStore.getState().updateProgress('chain_1', progress);

    const state = useDocumentStore.getState();
    expect(state.uploadProgress.get('chain_1')?.progress_pct).toBe(50);
    expect(state.documents[0].progress_pct).toBe(50);
    expect(state.documents[0].status).toBe('parsing');
  });

  it('deleteDocument 失败应保持文档列表不变', async () => {
    useDocumentStore.setState({ documents: [sampleDoc] });
    (documentApi.deleteDocument as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Delete failed'));

    await useDocumentStore.getState().deleteDocument('doc_1');

    const state = useDocumentStore.getState();
    expect(state.documents).toHaveLength(1);
    expect(state.error).toBe('Delete failed');
  });

  it('fetchDocuments 失败应设置 error', async () => {
    (documentApi.getDocuments as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Network error'));

    await useDocumentStore.getState().fetchDocuments('proj_1');

    const state = useDocumentStore.getState();
    expect(state.error).toBe('Network error');
  });
});
