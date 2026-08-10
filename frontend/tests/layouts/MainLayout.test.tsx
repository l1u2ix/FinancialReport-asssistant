// ============================================================
// MainLayout 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

// Mock stores
const mockAuth = {
  user: { user_id: 'u1', username: 'admin', role: 'admin' as const, project_ids: [], permissions: [] },
  logout: vi.fn(),
  isAuthenticated: true,
};

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => mockAuth),
}));

vi.mock('../../src/stores/uiStore', () => ({
  useUIStore: vi.fn(() => ({
    sidebarCollapsed: false,
    toggleSidebar: vi.fn(),
  })),
}));

// Mock Outlet
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...(actual as object),
    Outlet: () => <div data-testid="outlet">Content</div>,
    useParams: () => ({ projectId: 'proj_1' }),
  };
});

import MainLayout from '../../src/layouts/MainLayout';

describe('MainLayout', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('应渲染布局组件（不崩溃）', () => {
    render(
      <MemoryRouter>
        <MainLayout />
      </MemoryRouter>
    );
    // 验证标题存在
    expect(screen.getByText('财报分析中台')).toBeDefined();
  });

  it('应显示用户名', () => {
    render(
      <MemoryRouter>
        <MainLayout />
      </MemoryRouter>
    );
    expect(screen.getByText('admin')).toBeDefined();
  });

  it('应渲染子路由内容（Outlet）', () => {
    render(
      <MemoryRouter>
        <MainLayout />
      </MemoryRouter>
    );
    expect(screen.getByTestId('outlet')).toBeDefined();
  });

  it('有 projectId 时应显示文档管理菜单', () => {
    render(
      <MemoryRouter>
        <MainLayout />
      </MemoryRouter>
    );
    expect(screen.getByText('文档管理')).toBeDefined();
    expect(screen.getByText('对话分析')).toBeDefined();
  });

  it('侧边栏应包含工作台菜单', () => {
    render(
      <MemoryRouter>
        <MainLayout />
      </MemoryRouter>
    );
    expect(screen.getByText('工作台')).toBeDefined();
  });
});
