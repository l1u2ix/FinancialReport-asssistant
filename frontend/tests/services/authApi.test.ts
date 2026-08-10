// ============================================================
// 认证 API 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';

// Mock api 模块
const mockPost = vi.fn();
vi.mock('../../src/services/api', () => ({
  default: {
    post: (...args: unknown[]) => mockPost(...args),
    get: vi.fn(),
    put: vi.fn(),
    delete: vi.fn(),
  },
}));

import { authApi } from '../../src/services/authApi';

describe('authApi', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('login 应调用 POST /auth/login 并返回响应数据', async () => {
    const mockResponse = {
      data: {
        access_token: 'access-123',
        refresh_token: 'refresh-456',
        token_type: 'bearer',
        expires_in: 86400,
      },
    };
    mockPost.mockResolvedValue(mockResponse);

    const result = await authApi.login({ username: 'admin', password: 'admin' });

    expect(mockPost).toHaveBeenCalledWith('/auth/login', { username: 'admin', password: 'admin' });
    expect(result.access_token).toBe('access-123');
    expect(result.refresh_token).toBe('refresh-456');
    // [适配后端] 响应不应包含 user 字段
    expect((result as Record<string, unknown>).user).toBeUndefined();
  });

  it('login 应在 API 错误时抛出异常', async () => {
    mockPost.mockRejectedValue(new Error('401 Unauthorized'));

    await expect(authApi.login({ username: 'wrong', password: 'wrong' })).rejects.toThrow('401 Unauthorized');
  });

  it('refresh 应调用 POST /auth/refresh 并返回新 access_token', async () => {
    const mockResponse = {
      data: {
        access_token: 'new-access-789',
        token_type: 'bearer',
        expires_in: 86400,
      },
    };
    mockPost.mockResolvedValue(mockResponse);

    const result = await authApi.refresh({ refresh_token: 'refresh-456' });

    expect(mockPost).toHaveBeenCalledWith('/auth/refresh', { refresh_token: 'refresh-456' });
    expect(result.access_token).toBe('new-access-789');
    // [适配后端] refresh 不返回新的 refresh_token
    expect((result as Record<string, unknown>).refresh_token).toBeUndefined();
  });

  it('logout 应调用 POST /auth/logout', async () => {
    const mockResponse = { data: { message: '已登出' } };
    mockPost.mockResolvedValue(mockResponse);

    const result = await authApi.logout();

    expect(mockPost).toHaveBeenCalledWith('/auth/logout');
    expect(result.message).toBe('已登出');
  });

  it('refresh 失败应抛出错误', async () => {
    mockPost.mockRejectedValue(new Error('Invalid refresh token'));

    await expect(authApi.refresh({ refresh_token: 'invalid' })).rejects.toThrow('Invalid refresh token');
  });
});
