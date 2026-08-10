// ============================================================
// ProjectSettingsPage 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ProjectSettingsPage from '../../src/pages/ProjectSettingsPage';

// Mock useParams & useNavigate
const mockNavigate = vi.fn();
vi.mock('react-router-dom', () => ({
  useParams: () => ({ projectId: 'proj_test' }),
  useNavigate: () => mockNavigate,
}));

// Mock projectStore
const mockFetchProjects = vi.fn();
const mockSetCurrentProject = vi.fn();
const mockDeleteProject = vi.fn();

const sampleProject = {
  project_id: 'proj_test',
  name: '测试项目',
  owner: 'admin',
  status: 'active',
  member_count: 3,
  document_count: 5,
  created_at: '2026-07-15T10:30:00',
  updated_at: '2026-07-30T10:00:00',
};

let mockProjectStore = {
  currentProject: sampleProject as typeof sampleProject | null,
  fetchProjects: mockFetchProjects.mockResolvedValue(undefined),
  setCurrentProject: mockSetCurrentProject,
  deleteProject: mockDeleteProject,
  projects: [sampleProject],
  loading: false,
  error: null as string | null,
  createProject: vi.fn(),
};

vi.mock('../../src/stores/projectStore', () => ({
  useProjectStore: vi.fn(() => mockProjectStore),
}));

// Mock documentStore
const mockFetchDocuments = vi.fn();
let mockDocumentStore = {
  documents: [] as Array<{ status: string; doc_id: string }>,
  fetchDocuments: mockFetchDocuments,
  loading: false,
  error: null as string | null,
  total: 0,
  uploadProgress: new Map(),
  uploadDocument: vi.fn(),
  deleteDocument: vi.fn(),
  updateProgress: vi.fn(),
};

vi.mock('../../src/stores/documentStore', () => ({
  useDocumentStore: vi.fn(() => mockDocumentStore),
}));

describe('ProjectSettingsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockNavigate.mockReset();
    mockFetchProjects.mockReset().mockResolvedValue(undefined);
    mockDeleteProject.mockReset();
    mockFetchDocuments.mockReset();
    mockProjectStore = {
      ...mockProjectStore,
      currentProject: sampleProject,
      fetchProjects: mockFetchProjects.mockResolvedValue(undefined),
      deleteProject: mockDeleteProject,
    };
    mockDocumentStore = {
      ...mockDocumentStore,
      documents: [],
      fetchDocuments: mockFetchDocuments,
    };
  });

  it('应渲染"项目设置"标题', () => {
    render(<ProjectSettingsPage />);
    expect(screen.getByText('项目设置')).toBeDefined();
  });

  it('应渲染项目信息卡片，包含项目名称和创建时间', () => {
    render(<ProjectSettingsPage />);
    expect(screen.getByText('项目信息')).toBeDefined();
    expect(screen.getByText(sampleProject.name)).toBeDefined();
    expect(screen.getByText(sampleProject.project_id)).toBeDefined();
    // 创建时间会被 localeString 格式化
    expect(screen.getByText('创建时间')).toBeDefined();
  });

  it('成员管理卡片应显示 Empty 组件，包含"开发中"相关消息', () => {
    render(<ProjectSettingsPage />);
    expect(screen.getByText('成员管理')).toBeDefined();
    // Empty 组件描述文本包含"开发中"
    expect(screen.getByText(/开发中/)).toBeDefined();
  });

  it('点击删除按钮应打开确认弹窗', () => {
    render(<ProjectSettingsPage />);
    const deleteBtn = screen.getByRole('button', { name: /删/ });
    fireEvent.click(deleteBtn);

    // Modal 应出现
    expect(screen.getByText('确认删除项目')).toBeDefined();
    expect(screen.getByText('确认删除')).toBeDefined();
    // 弹窗中应包含项目名称（"确定要删除项目「测试项目」吗？"）- 用 getAllByText
    const projectNameEls = screen.getAllByText(/测试项目/);
    expect(projectNameEls.length).toBeGreaterThan(0);
  });

  it('删除时应检查是否有正在解析的文档并提醒用户', async () => {
    // 设置一个正在解析的文档
    mockDocumentStore.documents = [
      { status: 'parsing', doc_id: 'doc_processing' },
    ];

    render(<ProjectSettingsPage />);

    // 点击删除按钮打开 Modal
    const deleteBtn = screen.getByRole('button', { name: /删/ });
    fireEvent.click(deleteBtn);

    // 在 Modal 中点击确认删除
    const confirmBtn = screen.getByText('确认删除');
    fireEvent.click(confirmBtn);

    // 因为有正在解析的文档，deleteProject 不应被调用
    await waitFor(() => {
      expect(mockDeleteProject).not.toHaveBeenCalled();
    });
  });

  it('删除成功应导航到 /dashboard', async () => {
    // 所有文档都是 completed 状态
    mockDocumentStore.documents = [
      { status: 'completed', doc_id: 'doc_done' },
    ];
    mockDeleteProject.mockResolvedValue(undefined);

    render(<ProjectSettingsPage />);

    // 点击删除按钮
    const deleteBtn = screen.getByRole('button', { name: /删/ });
    fireEvent.click(deleteBtn);

    // 点击确认删除
    const confirmBtn = screen.getByText('确认删除');
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(mockDeleteProject).toHaveBeenCalledWith('proj_test');
    });

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith('/dashboard');
    });
  });

  it('应在挂载时调用 fetchProjects 并设置当前项目', async () => {
    render(<ProjectSettingsPage />);

    await waitFor(() => {
      expect(mockFetchProjects).toHaveBeenCalled();
    });
  });

  it('应在挂载时调用 fetchDocuments', () => {
    render(<ProjectSettingsPage />);
    expect(mockFetchDocuments).toHaveBeenCalledWith('proj_test', { page_size: 100 });
  });
});
