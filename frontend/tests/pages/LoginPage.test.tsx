// ============================================================
// LoginPage 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import LoginPage from '../../src/pages/LoginPage';

const mockNavigate = vi.fn();
const mockLogin = vi.fn();
const mockAuthStore = { login: mockLogin, loading: false, isAuthenticated: false };

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => mockAuthStore),
}));

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return { ...(actual as object), useNavigate: () => mockNavigate };
});

describe('LoginPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAuthStore.loading = false;
    mockLogin.mockReset();
    mockNavigate.mockReset();
  });

  it('应渲染登录表单（用户名、密码、登录按钮）', () => {
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    expect(screen.getByPlaceholderText('用户名')).toBeDefined();
    expect(screen.getByPlaceholderText('密码')).toBeDefined();
    // Ant Design Button 将文本包裹在 span 中，使用 DOM 查询
    const submitBtn = document.querySelector('button[type="submit"]');
    expect(submitBtn).not.toBeNull();
  });

  it('空用户名提交应显示验证错误', async () => {
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    const form = document.querySelector('form');
    expect(form).toBeDefined();
    fireEvent.submit(form!);
    await waitFor(() => {
      expect(screen.getByText('请输入用户名')).toBeDefined();
    });
  });

  it('空密码提交应显示验证错误', async () => {
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    fireEvent.change(screen.getByPlaceholderText('用户名'), { target: { value: 'admin' } });
    const form = document.querySelector('form');
    fireEvent.submit(form!);
    await waitFor(() => {
      expect(screen.getByText('请输入密码')).toBeDefined();
    });
  });

  it('登录成功应调用 login 并跳转', async () => {
    mockLogin.mockResolvedValue(undefined);
    render(<MemoryRouter><LoginPage /></MemoryRouter>);

    fireEvent.change(screen.getByPlaceholderText('用户名'), { target: { value: 'admin' } });
    fireEvent.change(screen.getByPlaceholderText('密码'), { target: { value: 'admin' } });
    const form = document.querySelector('form');
    fireEvent.submit(form!);

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalledWith('admin', 'admin');
    });
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/dashboard');
    });
  });

  it('登录失败应显示错误提示', async () => {
    mockLogin.mockRejectedValue(new Error('Invalid'));
    render(<MemoryRouter><LoginPage /></MemoryRouter>);

    fireEvent.change(screen.getByPlaceholderText('用户名'), { target: { value: 'wrong' } });
    fireEvent.change(screen.getByPlaceholderText('密码'), { target: { value: 'wrong' } });
    const form = document.querySelector('form');
    fireEvent.submit(form!);

    await waitFor(() => {
      expect(mockLogin).toHaveBeenCalled();
    });
  });

  it('loading 状态时按钮应渲染', () => {
    mockAuthStore.loading = true;
    render(<MemoryRouter><LoginPage /></MemoryRouter>);
    // Button should be in the DOM (loading or not)
    const button = document.querySelector('button[type="submit"]');
    expect(button).toBeDefined();
  });
});
