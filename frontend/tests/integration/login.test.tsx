// ============================================================
// 登录集成测试: 完整登录流程
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import AuthLayout from '../../src/layouts/AuthLayout';
import LoginPage from '../../src/pages/LoginPage';

// Mock authApi
const mockAuthLogin = vi.fn();
vi.mock('../../src/services/authApi', () => ({
  authApi: {
    login: mockAuthLogin,
    refresh: vi.fn(),
    logout: vi.fn(),
  },
}));

// Mock authStore
let isAuthenticated = false;

const mockLoginFn = vi.fn(async (username: string, password: string) => {
  await mockAuthLogin(username, password);
  isAuthenticated = true;
});

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => ({
    user: isAuthenticated ? { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] } : null,
    isAuthenticated,
    loading: false,
    error: null,
    accessToken: isAuthenticated ? 'mock-access-token' : null,
    refreshToken: isAuthenticated ? 'mock-refresh-token' : null,
    login: mockLoginFn,
    logout: vi.fn(() => { isAuthenticated = false; }),
    initialize: vi.fn(),
    refresh: vi.fn(),
  })),
}));

describe('登录集成测试', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    isAuthenticated = false;
    mockAuthLogin.mockReset();
    mockLoginFn.mockReset().mockImplementation(async (username: string, password: string) => {
      await mockAuthLogin(username, password);
      isAuthenticated = true;
    });
  });

  it('应渲染完整登录表单 UI', () => {
    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthLayout>
          <LoginPage />
        </AuthLayout>
      </MemoryRouter>
    );

    expect(screen.getByText('财报分析中台')).toBeDefined();
    expect(screen.getByPlaceholderText('用户名')).toBeDefined();
    expect(screen.getByPlaceholderText('密码')).toBeDefined();
    // Ant Design buttons may render Chinese text with spaces; use role query
    expect(screen.getByRole('button', { name: /登/ })).toBeDefined();
  });

  it('填写用户名和密码后点击登录应调用 authApi.login', async () => {
    mockAuthLogin.mockResolvedValue({});

    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthLayout>
          <LoginPage />
        </AuthLayout>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByPlaceholderText('用户名'), { target: { value: 'admin' } });
    fireEvent.change(screen.getByPlaceholderText('密码'), { target: { value: 'admin123' } });
    fireEvent.click(screen.getByRole('button', { name: /登/ }));

    await waitFor(() => {
      expect(mockAuthLogin).toHaveBeenCalledWith('admin', 'admin123');
    });
  });

  it('登录成功应调用 login 方法', async () => {
    mockAuthLogin.mockResolvedValue({
      access_token: 'test-access-token',
      refresh_token: 'test-refresh-token',
      token_type: 'bearer',
      expires_in: 86400,
    });

    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthLayout>
          <LoginPage />
        </AuthLayout>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByPlaceholderText('用户名'), { target: { value: 'admin' } });
    fireEvent.change(screen.getByPlaceholderText('密码'), { target: { value: 'admin123' } });
    fireEvent.click(screen.getByRole('button', { name: /登/ }));

    await waitFor(() => {
      expect(mockLoginFn).toHaveBeenCalledWith('admin', 'admin123');
    });
  });

  it('登录失败应保持表单显示', async () => {
    mockLoginFn.mockRejectedValue(new Error('Invalid credentials'));

    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthLayout>
          <LoginPage />
        </AuthLayout>
      </MemoryRouter>
    );

    fireEvent.change(screen.getByPlaceholderText('用户名'), { target: { value: 'wrong' } });
    fireEvent.change(screen.getByPlaceholderText('密码'), { target: { value: 'wrong' } });
    fireEvent.click(screen.getByRole('button', { name: /登/ }));

    await waitFor(() => {
      expect(mockLoginFn).toHaveBeenCalled();
    });

    // 登录失败后表单仍在
    expect(screen.getByRole('button', { name: /登/ })).toBeDefined();
  });
});
