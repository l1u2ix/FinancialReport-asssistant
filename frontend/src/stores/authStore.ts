// ============================================================
// 认证状态管理 (authStore)
// [适配后端] 登录响应无 user 字段，从 JWT payload 解析用户信息
// ============================================================

import { create } from 'zustand';
import { authApi } from '../services/authApi';
import type { User } from '../types';

interface AuthState {
  user: User | null;
  accessToken: string | null;
  refreshToken: string | null;
  isAuthenticated: boolean;
  loading: boolean;
  error: string | null;

  // 方法
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  refresh: () => Promise<void>;
  initialize: () => void;
}

/**
 * 从 JWT payload 中解析用户信息
 * [适配后端] 后端登录接口不返回 user 对象，需从 JWT 解析
 */
function parseJwtPayload(token: string): User | null {
  try {
    const base64Url = token.split('.')[1];
    const base64 = base64Url.replace(/-/g, '+').replace(/_/g, '/');
    const jsonPayload = decodeURIComponent(
      atob(base64)
        .split('')
        .map(c => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
        .join('')
    );
    const payload = JSON.parse(jsonPayload);
    return {
      user_id: payload.user_id || payload.sub || '',
      username: payload.username || '',
      role: payload.role || 'analyst',
      project_ids: payload.project_ids || [],
      permissions: payload.permissions || [],
    };
  } catch {
    console.error('Failed to parse JWT payload');
    return null;
  }
}

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  accessToken: null,
  refreshToken: null,
  isAuthenticated: false,
  loading: false,
  error: null,

  // 从 localStorage 恢复 Token（应用启动时调用）
  initialize: () => {
    const accessToken = localStorage.getItem('access_token');
    const refreshToken = localStorage.getItem('refresh_token');

    if (accessToken && refreshToken) {
      // [适配后端] 用户信息从 JWT 解析，而非 localStorage 存储
      const user = parseJwtPayload(accessToken);
      if (user) {
        set({
          accessToken,
          refreshToken,
          user,
          isAuthenticated: true,
        });
      } else {
        // JWT 解析失败，清除无效数据
        localStorage.removeItem('access_token');
        localStorage.removeItem('refresh_token');
      }
    }
  },

  // 登录
  login: async (username: string, password: string) => {
    set({ loading: true, error: null });
    try {
      // 1. 调用登录 API
      const response = await authApi.login({ username, password });
      const { access_token, refresh_token } = response;

      // 2. 保存到 localStorage
      localStorage.setItem('access_token', access_token);
      localStorage.setItem('refresh_token', refresh_token);

      // 3. [适配后端] 从 JWT 解析用户信息
      const user = parseJwtPayload(access_token);

      // 4. 更新状态
      set({
        accessToken: access_token,
        refreshToken: refresh_token,
        user,
        isAuthenticated: true,
        loading: false,
        error: null,
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '登录失败';
      set({
        loading: false,
        error: errorMessage,
        isAuthenticated: false,
      });
      throw error;
    }
  },

  // 登出
  logout: () => {
    // 1. 尝试调用后端登出（fire-and-forget）
    Promise.resolve(authApi.logout()).catch(() => { /* 忽略登出 API 错误 */ });

    // 2. 清除 localStorage
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');

    // 3. 重置状态
    set({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
    });

    // 4. 跳转到登录页
    window.location.href = '/login';
  },

  // 刷新 Token
  refresh: async () => {
    const { refreshToken } = get();
    if (!refreshToken) {
      get().logout();
      return;
    }

    try {
      // 1. 调用刷新 API
      const response = await authApi.refresh({ refresh_token: refreshToken });
      const { access_token } = response;

      // 2. 更新 localStorage 和状态
      localStorage.setItem('access_token', access_token);
      set({ accessToken: access_token });
    } catch {
      // 刷新失败，强制登出
      get().logout();
    }
  },
}));
