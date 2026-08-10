// ============================================================
// dashboardStore 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useDashboardStore } from '../../src/stores/dashboardStore';

// Mock api 模块
vi.mock('../../src/services/api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

vi.mock('../../src/services/documentApi', () => ({
  documentApi: {
    getDocuments: vi.fn(),
    uploadDocument: vi.fn(),
    deleteDocument: vi.fn(),
    getDocumentStatus: vi.fn(),
    getDocumentFileUrl: vi.fn(),
  },
}));

import api from '../../src/services/api';
import { documentApi } from '../../src/services/documentApi';

describe('dashboardStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useDashboardStore.setState({
      healthStatus: null,
      recentDocuments: [],
      loading: false,
      error: null,
    });
  });

  it('fetchHealth 成功应更新 healthStatus', async () => {
    const mockHealth = {
      overall: 'healthy' as const,
      components: [{ name: 'redis', healthy: true, latency_ms: 2.0, detail: 'connected' }],
      system_memory_pct: 0.45,
      gpu_vram_used_mb: 1700,
      gpu_vram_total_mb: 6144,
      disk_free_gb: 200,
    };
    (api.get as ReturnType<typeof vi.fn>).mockResolvedValue({ data: mockHealth });

    await useDashboardStore.getState().fetchHealth();

    const state = useDashboardStore.getState();
    expect(state.healthStatus?.overall).toBe('healthy');
    expect(state.healthStatus?.components).toHaveLength(1);
    expect(state.healthStatus?.system_memory_pct).toBe(0.45);
  });

  it('fetchHealth 失败不应抛出异常（静默处理）', async () => {
    (api.get as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Network error'));

    // 不应抛出异常
    await expect(useDashboardStore.getState().fetchHealth()).resolves.toBeUndefined();

    const state = useDashboardStore.getState();
    expect(state.loading).toBe(false);
  });

  it('fetchRecentDocuments 成功应更新最近文档', async () => {
    const mockDocs = [
      { doc_id: 'd1', filename: 'a.pdf', file_size: 1000, status: 'completed', progress_pct: 100, project_id: 'p1', task_chain_id: 'c1', created_at: '', updated_at: '' },
      { doc_id: 'd2', filename: 'b.pdf', file_size: 2000, status: 'completed', progress_pct: 100, project_id: 'p1', task_chain_id: 'c2', created_at: '', updated_at: '' },
    ];
    (documentApi.getDocuments as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: mockDocs, total: 2, page: 1, page_size: 5,
    });

    await useDashboardStore.getState().fetchRecentDocuments('proj_1');

    const state = useDashboardStore.getState();
    expect(state.recentDocuments).toHaveLength(2);
    expect(state.loading).toBe(false);
  });

  it('fetchRecentDocuments 失败应设置 error', async () => {
    (documentApi.getDocuments as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Failed'));

    await useDashboardStore.getState().fetchRecentDocuments('proj_1');

    const state = useDashboardStore.getState();
    expect(state.error).toBe('Failed');
    expect(state.loading).toBe(false);
  });
});
