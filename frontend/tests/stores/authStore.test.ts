// ============================================================
// authStore 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useAuthStore } from '../../src/stores/authStore';

// Mock auth API
vi.mock('../../src/services/authApi', () => ({
  authApi: {
    login: vi.fn(),
    refresh: vi.fn(),
    logout: vi.fn(),
  },
}));

import { authApi } from '../../src/services/authApi';

// localStorage mock
const store: Record<string, string> = {};
const localStorageMock = {
  getItem: vi.fn((key: string) => store[key] ?? null),
  setItem: vi.fn((key: string, value: string) => { store[key] = value; }),
  removeItem: vi.fn((key: string) => { delete store[key]; }),
  clear: vi.fn(() => { Object.keys(store).forEach(k => delete store[k]); }),
};
Object.defineProperty(globalThis, 'localStorage', { value: localStorageMock, writable: true });

describe('authStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorageMock.clear();
    useAuthStore.setState({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
      loading: false,
      error: null,
    });
  });

  it('初始状态应为未认证', () => {
    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
    expect(state.user).toBeNull();
    expect(state.accessToken).toBeNull();
  });

  it('initialize 应从 localStorage 恢复 Token', () => {
    // 创建一个有效的 JWT token（仅用于测试，payload 是有效的 base64 编码）
    const header = btoa(JSON.stringify({ alg: 'HS256' }));
    const payload = btoa(JSON.stringify({ user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] }));
    const token = `${header}.${payload}.sig`;
    localStorageMock.setItem('access_token', token);
    localStorageMock.setItem('refresh_token', 'refresh-1');

    expect(localStorage.getItem('access_token')).toBe(token);

    const store = useAuthStore.getState();
    store.initialize();

    const newState = useAuthStore.getState();
    expect(newState.isAuthenticated).toBe(true);
    expect(newState.accessToken).toBe(token);
    expect(newState.refreshToken).toBe('refresh-1');
    expect(newState.user).toBeDefined();
    expect(newState.user?.username).toBe('admin');
  });

  it('initialize 在无 Token 时应保持未认证', () => {
    useAuthStore.getState().initialize();
    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
  });

  it('login 成功应设置认证状态', async () => {
    const header = btoa(JSON.stringify({ alg: 'HS256' }));
    const payload = btoa(JSON.stringify({ user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] }));
    const token = `${header}.${payload}.sig`;

    (authApi.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: token,
      refresh_token: 'refresh-1',
      token_type: 'bearer',
      expires_in: 86400,
    });

    await useAuthStore.getState().login('admin', 'admin');

    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(true);
    expect(state.accessToken).toBe(token);
    expect(state.user?.username).toBe('admin');
    expect(localStorageMock.setItem).toHaveBeenCalledWith('access_token', token);
  });

  it('login 失败应抛出错误并有 error 状态', async () => {
    (authApi.login as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Invalid credentials'));

    await expect(useAuthStore.getState().login('admin', 'wrong')).rejects.toThrow('Invalid credentials');

    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
    expect(state.error).toBe('Invalid credentials');
  });

  it('login 失败应保持未认证状态', async () => {
    (authApi.login as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Unauthorized'));

    try {
      await useAuthStore.getState().login('admin', 'wrong');
    } catch { /* expected */ }

    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
    expect(state.user).toBeNull();
  });

  it('logout 应清除状态和 localStorage', () => {
    // 先设置认证状态
    useAuthStore.setState({
      user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
      accessToken: 'at', refreshToken: 'rt', isAuthenticated: true,
    });

    useAuthStore.getState().logout();

    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
    expect(state.user).toBeNull();
    expect(state.accessToken).toBeNull();
    expect(state.refreshToken).toBeNull();
    expect(localStorageMock.removeItem).toHaveBeenCalledWith('access_token');
    expect(localStorageMock.removeItem).toHaveBeenCalledWith('refresh_token');
  });

  it('refresh 成功应更新 access_token', async () => {
    useAuthStore.setState({ refreshToken: 'rt-old' });
    (authApi.refresh as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'new-at',
      token_type: 'bearer',
      expires_in: 86400,
    });

    await useAuthStore.getState().refresh();

    const state = useAuthStore.getState();
    expect(state.accessToken).toBe('new-at');
    expect(localStorageMock.setItem).toHaveBeenCalledWith('access_token', 'new-at');
  });

  it('refresh 无 refreshToken 应调用 logout', async () => {
    // 预置认证状态
    useAuthStore.setState({
      user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
      accessToken: 'at', refreshToken: null, isAuthenticated: true,
    });

    await useAuthStore.getState().refresh();

    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
  });

  it('refresh 失败应调用 logout', async () => {
    useAuthStore.setState({
      user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
      accessToken: 'at', refreshToken: 'invalid', isAuthenticated: true,
    });
    (authApi.refresh as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Invalid'));

    await useAuthStore.getState().refresh();

    const state = useAuthStore.getState();
    expect(state.isAuthenticated).toBe(false);
  });
});
