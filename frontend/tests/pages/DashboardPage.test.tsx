// ============================================================
// DashboardPage 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DashboardPage from '../../src/pages/DashboardPage';

// ── Mock 数据 ──
const mockHealthHealthy = {
  overall: 'healthy' as const,
  components: [
    { name: 'redis', healthy: true, latency_ms: 2.0, detail: 'connected' },
    { name: 'minio', healthy: true, latency_ms: 5.0, detail: 'connected' },
    { name: 'llm', healthy: true, latency_ms: 120.0, detail: 'ok' },
  ],
  system_memory_pct: 0.45,
  gpu_vram_used_mb: 3200,
  gpu_vram_total_mb: 8192,
  disk_free_gb: 150.5,
};

const mockProjects = [
  {
    project_id: 'proj_1',
    name: '项目 Alpha',
    owner: 'admin',
    status: 'active',
    member_count: 5,
    document_count: 12,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-07-01T00:00:00Z',
  },
  {
    project_id: 'proj_2',
    name: '项目 Beta',
    owner: 'user1',
    status: 'active',
    member_count: 3,
    document_count: 7,
    created_at: '2026-02-01T00:00:00Z',
    updated_at: '2026-06-01T00:00:00Z',
  },
];

// ── Mock stores ──
const mockFetchHealth = vi.fn();
const mockFetchRecentDocuments = vi.fn();
const mockFetchProjects = vi.fn();
const mockCreateProject = vi.fn();

let mockDashboardStoreState = {
  healthStatus: mockHealthHealthy as typeof mockHealthHealthy | null,
  recentDocuments: [] as {
    doc_id: string;
    filename: string;
    file_size: number;
    status: string;
    progress_pct: number;
    project_id: string;
    task_chain_id: string;
    created_at: string;
    updated_at: string;
  }[],
  loading: false,
  error: null as string | null,
  fetchHealth: mockFetchHealth,
  fetchRecentDocuments: mockFetchRecentDocuments,
};

let mockProjectStoreState = {
  projects: [] as typeof mockProjects,
  currentProject: null as (typeof mockProjects)[0] | null,
  loading: false,
  error: null as string | null,
  fetchProjects: mockFetchProjects,
  createProject: mockCreateProject,
  setCurrentProject: vi.fn(),
  deleteProject: vi.fn(),
};

vi.mock('../../src/stores/dashboardStore', () => ({
  useDashboardStore: vi.fn(() => mockDashboardStoreState),
}));

vi.mock('../../src/stores/projectStore', () => ({
  useProjectStore: vi.fn(() => mockProjectStoreState),
}));

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => ({
    user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
    isAuthenticated: true,
    loading: false,
  })),
}));

vi.mock('../../src/stores/documentStore', () => ({
  useDocumentStore: vi.fn(() => ({
    documents: [],
    loading: false,
    uploadDocument: vi.fn(),
  })),
}));

vi.mock('../../src/stores/chatStore', () => ({
  useChatStore: vi.fn(() => ({ sessions: [], messages: [] })),
}));

vi.mock('../../src/stores/uiStore', () => ({
  useUIStore: vi.fn(() => ({ sidebarCollapsed: false, globalLoading: false, notifications: [] })),
}));

// ── Mock react-router-dom ──
const mockNavigate = vi.fn();
const mockUseParams = vi.fn(() => ({}));

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...(actual as object),
    useNavigate: () => mockNavigate,
    useParams: () => mockUseParams(),
  };
});

// ── Helper: render with MemoryRouter ──
function renderDashboard() {
  return render(
    <MemoryRouter>
      <DashboardPage />
    </MemoryRouter>
  );
}

// ── Tests ──
describe('DashboardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseParams.mockReturnValue({});
    mockDashboardStoreState = {
      healthStatus: mockHealthHealthy,
      recentDocuments: [],
      loading: false,
      error: null,
      fetchHealth: mockFetchHealth,
      fetchRecentDocuments: mockFetchRecentDocuments,
    };
    mockProjectStoreState = {
      projects: mockProjects,
      currentProject: null,
      loading: false,
      error: null,
      fetchProjects: mockFetchProjects,
      createProject: mockCreateProject,
      setCurrentProject: vi.fn(),
      deleteProject: vi.fn(),
    };
    mockFetchHealth.mockResolvedValue(undefined);
    mockFetchProjects.mockResolvedValue(undefined);
    mockFetchRecentDocuments.mockResolvedValue(undefined);
    mockCreateProject.mockResolvedValue(undefined);
  });

  // ── 1. 全局工作台渲染 ──
  it('应渲染全局工作台（无 projectId 时显示系统监控和项目列表）', () => {
    mockUseParams.mockReturnValue({});
    renderDashboard();

    // 全局工作台特征：标题 "工作台"
    expect(screen.getByText('工作台')).toBeDefined();

    // 系统资源监控卡片
    expect(screen.getByText('系统资源监控')).toBeDefined();

    // 项目列表卡片
    expect(screen.getByText('我的项目')).toBeDefined();

    // 项目卡片应显示
    expect(screen.getByText('项目 Alpha')).toBeDefined();
    expect(screen.getByText('项目 Beta')).toBeDefined();
  });

  // ── 2. 项目工作台渲染 ──
  it('应渲染项目工作台（有 projectId 时显示项目名、上传、文档、快捷入口）', () => {
    mockUseParams.mockReturnValue({ projectId: 'proj_1' });
    renderDashboard();

    // 项目标题（含项目名）
    expect(screen.getByText(/项目 Alpha/)).toBeDefined();

    // 快速上传卡片
    expect(screen.getByText('快速上传')).toBeDefined();

    // 快速入口按钮
    expect(screen.getByText('开始对话')).toBeDefined();
    expect(screen.getByText('文档管理')).toBeDefined();
    expect(screen.getByText('财报对比')).toBeDefined();
    expect(screen.getByText('项目设置')).toBeDefined();
  });

  // ── 3. fetchHealth/fetchProjects 在挂载时调用 ──
  it('挂载时应调用 fetchHealth 和 fetchProjects', () => {
    mockUseParams.mockReturnValue({});
    renderDashboard();

    expect(mockFetchHealth).toHaveBeenCalledTimes(1);
    expect(mockFetchProjects).toHaveBeenCalledTimes(1);
  });

  // ── 4. 项目工作台挂载时调用 fetchRecentDocuments ──
  it('有 projectId 时挂载应调用 fetchRecentDocuments', () => {
    mockUseParams.mockReturnValue({ projectId: 'proj_1' });
    renderDashboard();

    expect(mockFetchRecentDocuments).toHaveBeenCalledWith('proj_1');
    expect(mockFetchRecentDocuments).toHaveBeenCalledTimes(1);
  });

  // ── 5. 新建项目弹窗打开/关闭 ──
  it('点击"新建项目"按钮应打开新建项目弹窗', async () => {
    mockUseParams.mockReturnValue({});
    renderDashboard();

    // 无弹窗时不应存在输入框
    expect(screen.queryByPlaceholderText('输入项目名称')).toBeNull();

    // 点击项目列表中的"新建项目"按钮
    const createBtn = screen.getByText('新建项目').closest('button')!;
    fireEvent.click(createBtn);

    // 弹窗应出现 — Modal 标题为 "新建项目"
    await waitFor(() => {
      expect(screen.getByText('项目名称')).toBeDefined();
    });
    expect(screen.getByPlaceholderText('输入项目名称')).toBeDefined();

    // Modal 应渲染（通过 ant-modal 类名）
    expect(document.querySelector('.ant-modal')).not.toBeNull();

    // Modal footer 中应有取消和创建按钮
    const modalFooter = document.querySelector('.ant-modal-footer');
    expect(modalFooter).not.toBeNull();
    const buttons = modalFooter!.querySelectorAll('button');
    expect(buttons.length).toBeGreaterThanOrEqual(2);
  });

  // ── 6. 新建项目提交 ──
  it('填写项目名称并点击创建应调用 createProject', async () => {
    mockUseParams.mockReturnValue({});
    renderDashboard();

    // 打开弹窗
    fireEvent.click(screen.getByText('新建项目').closest('button')!);

    await waitFor(() => {
      expect(screen.getByPlaceholderText('输入项目名称')).toBeDefined();
    });

    // 输入项目名称
    const input = screen.getByPlaceholderText('输入项目名称');
    fireEvent.change(input, { target: { value: '新项目' } });

    // 点击"创建"按钮（Modal footer 第二个 button）
    const modalFooter = document.querySelector('.ant-modal-footer');
    const buttons = modalFooter!.querySelectorAll('button');
    fireEvent.click(buttons[1]); // 创建/OK 按钮

    await waitFor(() => {
      expect(mockCreateProject).toHaveBeenCalledWith({ name: '新项目' });
    });
  });

  // ── 7. 快捷入口按钮导航 ──
  it('项目工作台快捷入口按钮应正确导航', () => {
    mockUseParams.mockReturnValue({ projectId: 'proj_1' });
    renderDashboard();

    fireEvent.click(screen.getByText('开始对话').closest('button')!);
    expect(mockNavigate).toHaveBeenCalledWith('/projects/proj_1/chat');

    fireEvent.click(screen.getByText('文档管理').closest('button')!);
    expect(mockNavigate).toHaveBeenCalledWith('/projects/proj_1/documents');

    fireEvent.click(screen.getByText('财报对比').closest('button')!);
    expect(mockNavigate).toHaveBeenCalledWith('/projects/proj_1/compare');

    fireEvent.click(screen.getByText('项目设置').closest('button')!);
    expect(mockNavigate).toHaveBeenCalledWith('/projects/proj_1/settings');
  });

  // ── 8. 空项目名称时不应调用 createProject ──
  it('空项目名称时不应提交创建', async () => {
    mockUseParams.mockReturnValue({});
    renderDashboard();

    fireEvent.click(screen.getByText('新建项目').closest('button')!);

    await waitFor(() => {
      expect(screen.getByPlaceholderText('输入项目名称')).toBeDefined();
    });

    // 不输入任何内容，直接点击创建
    const modalFooter = document.querySelector('.ant-modal-footer');
    const buttons = modalFooter!.querySelectorAll('button');
    fireEvent.click(buttons[1]); // 创建按钮

    // createProject 不应被调用（空名称守卫）
    expect(mockCreateProject).not.toHaveBeenCalled();
  });
});
