// ============================================================
// 工作台状态管理 (dashboardStore)
// [适配后端] HealthStatus 使用新结构：{overall, components: [{name, healthy, latency_ms, detail}]}
// ============================================================

import { create } from 'zustand';
import api from '../services/api';
import { documentApi } from '../services/documentApi';
import type { HealthStatus, Document } from '../types';

interface DashboardState {
  healthStatus: HealthStatus | null;
  recentDocuments: Document[];
  loading: boolean;
  error: string | null;

  // 方法
  fetchHealth: () => Promise<void>;
  fetchRecentDocuments: (projectId: string) => Promise<void>;
}

export const useDashboardStore = create<DashboardState>((set) => ({
  healthStatus: null,
  recentDocuments: [],
  loading: false,
  error: null,

  // 获取系统健康状态
  fetchHealth: async () => {
    set({ loading: true, error: null });
    try {
      // [适配后端] 直接调用 /admin/health，响应结构为 {overall, components: [...], ...}
      const response = await api.get<HealthStatus>('/admin/health');
      set({
        healthStatus: response.data,
        loading: false,
      });
    } catch {
      set({ loading: false });
      // 健康检查失败不显示 Toast，避免频繁打扰
    }
  },

  // 获取最近文档
  fetchRecentDocuments: async (projectId) => {
    set({ loading: true, error: null });
    try {
      const response = await documentApi.getDocuments(projectId, { page_size: 5 });
      set({
        recentDocuments: response.items.slice(0, 5), // 只取最近 5 份
        loading: false,
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '获取最近文档失败';
      set({ loading: false, error: errorMessage });
    }
  },
}));
