// ============================================================
// 路由配置测试
// ============================================================
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';

// Mock authStore to return authenticated
vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => ({
    user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
    isAuthenticated: true,
    initialize: vi.fn(),
    logout: vi.fn(),
    accessToken: 'test-token',
    refreshToken: null,
    loading: false,
    error: null,
    login: vi.fn(),
    refresh: vi.fn(),
  })),
}));

vi.mock('../../src/stores/uiStore', () => ({
  useUIStore: vi.fn(() => ({
    sidebarCollapsed: false,
    toggleSidebar: vi.fn(),
  })),
}));

vi.mock('../../src/stores/dashboardStore', () => ({
  useDashboardStore: vi.fn(() => ({
    healthStatus: null,
    fetchHealth: vi.fn(),
    fetchRecentDocuments: vi.fn(),
  })),
}));

import { router } from '../../src/router';

describe('路由配置', () => {
  it('路由对象应包含 /login 路由', () => {
    const pathNames = router.routes.map(r => r.path);
    expect(pathNames).toContain('/login');
  });

  it('路由对象应包含 /403 路由', () => {
    const pathNames = router.routes.map(r => r.path);
    expect(pathNames).toContain('/403');
  });

  it('路由对象应包含根路由 /', () => {
    const pathNames = router.routes.map(r => r.path);
    expect(pathNames).toContain('/');
  });

  it('/login 路由应可渲染（不崩溃）', () => {
    const testRouter = createMemoryRouter(router.routes, {
      initialEntries: ['/login'],
    });
    render(<RouterProvider router={testRouter} />);
    expect(true).toBe(true); // 不崩溃即可
  });

  it('/403 路由应可渲染（不崩溃）', () => {
    const testRouter = createMemoryRouter(router.routes, {
      initialEntries: ['/403'],
    });
    render(<RouterProvider router={testRouter} />);
    expect(true).toBe(true);
  });

  it('根路由应存在 children 配置', () => {
    const rootRoute = router.routes.find(r => r.path === '/');
    expect(rootRoute).toBeDefined();
    expect(rootRoute!.children).toBeDefined();
  });
});
