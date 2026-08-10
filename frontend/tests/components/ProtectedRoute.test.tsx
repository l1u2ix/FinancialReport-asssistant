// ============================================================
// ProtectedRoute 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

// Mock authStore
const mockAuthStore = {
  isAuthenticated: false,
  initialize: vi.fn(),
};

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => mockAuthStore),
}));

import ProtectedRoute from '../../src/components/ProtectedRoute';

describe('ProtectedRoute', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAuthStore.isAuthenticated = false;
    mockAuthStore.initialize = vi.fn();
  });

  it('应用启动时应调用 initialize', () => {
    render(
      <MemoryRouter>
        <ProtectedRoute />
      </MemoryRouter>
    );
    expect(mockAuthStore.initialize).toHaveBeenCalled();
  });

  it('未登录应跳转到 /login', async () => {
    mockAuthStore.isAuthenticated = false;
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <Routes>
          <Route path="/login" element={<div>Login Page</div>} />
          <Route element={<ProtectedRoute />}>
            <Route path="/dashboard" element={<div>Dashboard</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Login Page')).toBeDefined();
    });
  });

  it('已登录应渲染子路由内容', async () => {
    mockAuthStore.isAuthenticated = true;
    render(
      <MemoryRouter initialEntries={['/dashboard']}>
        <Routes>
          <Route path="/login" element={<div>Login</div>} />
          <Route element={<ProtectedRoute />}>
            <Route path="/dashboard" element={<div>Dashboard Content</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Dashboard Content')).toBeDefined();
    });
  });

  it('初始化期间应显示加载状态', () => {
    mockAuthStore.isAuthenticated = false;
    const { container } = render(
      <MemoryRouter>
        <ProtectedRoute />
      </MemoryRouter>
    );
    // 应显示 Spin 加载组件
    expect(container.querySelector('.ant-spin')).toBeDefined();
  });
});
