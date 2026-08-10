// ============================================================
// Axios 实例 + 拦截器测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';

// 为 jsdom 环境提供 localStorage mock
const localStorageMock = (() => {
  let store: Record<string, string> = {};
  return {
    getItem: vi.fn((key: string) => store[key] ?? null),
    setItem: vi.fn((key: string, value: string) => { store[key] = value; }),
    removeItem: vi.fn((key: string) => { delete store[key]; }),
    clear: vi.fn(() => { store = {}; }),
    get length() { return Object.keys(store).length; },
    key: vi.fn((index: number) => Object.keys(store)[index] ?? null),
  };
})();
Object.defineProperty(globalThis, 'localStorage', { value: localStorageMock, writable: true });

// 保存拦截器回调引用（在 mock 的 use 函数中设置）
let capturedRequestFulfill: ((config: Record<string, unknown>) => Record<string, unknown>) | null = null;
let capturedResponseError: ((error: Record<string, unknown>) => Promise<unknown>) | null = null;

const mockAxiosPost = vi.fn();

vi.mock('axios', () => {
  return {
    default: {
      create: vi.fn(() => ({
        interceptors: {
          request: {
            use: vi.fn((fn: unknown) => {
              capturedRequestFulfill = fn as typeof capturedRequestFulfill;
            }),
          },
          response: {
            use: vi.fn((fulfill: unknown, reject: unknown) => {
              capturedResponseError = reject as typeof capturedResponseError;
            }),
          },
        },
        get: vi.fn(),
        post: vi.fn(),
        put: vi.fn(),
        delete: vi.fn(),
      })),
      post: mockAxiosPost,
    },
  };
});

describe('API 服务层 — Axios 实例配置', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorageMock.clear();
    capturedRequestFulfill = null;
    capturedResponseError = null;
    vi.resetModules();
  });

  it('应正确加载 API 模块', async () => {
    const module = await import('../../src/services/api');
    expect(module.default).toBeDefined();
  });

  it('请求拦截器应附加 Authorization header（有 token 时）', async () => {
    localStorageMock.setItem('access_token', 'test-jwt-token');
    await import('../../src/services/api');

    expect(capturedRequestFulfill).not.toBeNull();
    const config = { headers: {} };
    const result = capturedRequestFulfill!(config);
    expect(result.headers).toEqual({ Authorization: 'Bearer test-jwt-token' });
  });

  it('请求拦截器不附加 Authorization header（无 token 时）', async () => {
    await import('../../src/services/api');

    expect(capturedRequestFulfill).not.toBeNull();
    const config = { headers: {} };
    const result = capturedRequestFulfill!(config);
    expect(result.headers).toEqual({});
  });

  it('请求拦截器应保留已有的自定义 headers', async () => {
    localStorageMock.setItem('access_token', 'test-jwt');
    await import('../../src/services/api');

    const config = {
      headers: { 'Content-Type': 'application/json', 'X-Custom': 'value' },
    };
    const result = capturedRequestFulfill!(config);
    expect(result.headers['Content-Type']).toBe('application/json');
    expect(result.headers['X-Custom']).toBe('value');
    expect(result.headers['Authorization']).toBe('Bearer test-jwt');
  });

  it('响应拦截器：401 无 refresh_token 应清除 localStorage', async () => {
    localStorageMock.setItem('access_token', 'expired');
    // 不设置 refresh_token
    await import('../../src/services/api');

    expect(capturedResponseError).not.toBeNull();
    const error = {
      config: { headers: {}, _retry: false },
      response: { status: 401 },
    };

    try {
      await capturedResponseError!(error);
    } catch {
      // 预期抛出异常（刷新失败）
    }
    // 验证清除
    expect(localStorageMock.getItem('access_token')).toBeNull();
  });

  it('响应拦截器：非 401 错误应直接 reject', async () => {
    await import('../../src/services/api');

    expect(capturedResponseError).not.toBeNull();
    const error = {
      config: { headers: {} },
      response: { status: 500, data: { message: 'Server error' } },
    };

    await expect(capturedResponseError!(error)).rejects.toEqual(error);
  });

  it('响应拦截器：无 response 的网络错误应直接 reject', async () => {
    await import('../../src/services/api');

    expect(capturedResponseError).not.toBeNull();
    const error = { config: { headers: {} } };

    await expect(capturedResponseError!(error)).rejects.toEqual(error);
  });

  it('响应拦截器：403 错误应直接 reject', async () => {
    await import('../../src/services/api');

    expect(capturedResponseError).not.toBeNull();
    const error = {
      config: { headers: {} },
      response: { status: 403, data: { message: 'Forbidden' } },
    };

    await expect(capturedResponseError!(error)).rejects.toEqual(error);
  });

  it('响应拦截器：已标记 _retry 的 401 请求不应再次刷新', async () => {
    localStorageMock.setItem('access_token', 'expired');
    localStorageMock.setItem('refresh_token', 'some-refresh');
    await import('../../src/services/api');

    const error = {
      config: { headers: {}, _retry: true },
      response: { status: 401 },
    };

    await expect(capturedResponseError!(error)).rejects.toEqual(error);
  });

  it('Token 刷新：有效 refresh_token 时调用 refresh API', async () => {
    localStorageMock.setItem('access_token', 'expired');
    localStorageMock.setItem('refresh_token', 'valid-refresh');

    // Mock refresh 成功
    mockAxiosPost.mockResolvedValue({
      data: { access_token: 'new-access', token_type: 'bearer', expires_in: 86400 },
    });

    await import('../../src/services/api');

    const error = {
      config: { headers: {}, _retry: false },
      response: { status: 401 },
    };

    try {
      await capturedResponseError!(error);
    } catch {
      // 可能因后续逻辑失败
    }

    // 验证 refresh API 被调用
    expect(mockAxiosPost).toHaveBeenCalled();
    const callArgs = mockAxiosPost.mock.calls[0];
    expect(callArgs[0]).toContain('/auth/refresh');
    expect(callArgs[1]).toEqual({ refresh_token: 'valid-refresh' });
  });
});
