// ============================================================
// UI 状态管理 (uiStore)
// 管理侧边栏折叠、全局加载、通知提示
// ============================================================

import { create } from 'zustand';
import type { Notification } from '../types';

interface UIState {
  sidebarCollapsed: boolean;
  globalLoading: boolean;
  notifications: Notification[];

  // 方法
  toggleSidebar: () => void;
  setGlobalLoading: (loading: boolean) => void;
  addNotification: (notification: Omit<Notification, 'id'>) => void;
  removeNotification: (id: string) => void;
}

export const useUIStore = create<UIState>((set, get) => ({
  sidebarCollapsed: false,
  globalLoading: false,
  notifications: [],

  toggleSidebar: () => {
    set((state) => ({ sidebarCollapsed: !state.sidebarCollapsed }));
  },

  setGlobalLoading: (loading) => {
    set({ globalLoading: loading });
  },

  addNotification: (notification) => {
    const id = `notif_${Date.now()}`;
    set((state) => ({
      notifications: [...state.notifications, { ...notification, id }],
    }));

    // 自动移除（默认 3 秒）
    const duration = notification.duration || 3000;
    setTimeout(() => {
      get().removeNotification(id);
    }, duration);
  },

  removeNotification: (id) => {
    set((state) => ({
      notifications: state.notifications.filter(n => n.id !== id),
    }));
  },
}));
