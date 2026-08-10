// ============================================================
// projectStore 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useProjectStore } from '../../src/stores/projectStore';

vi.mock('../../src/services/projectApi', () => ({
  projectApi: {
    getProjects: vi.fn(),
    createProject: vi.fn(),
    getProject: vi.fn(),
    deleteProject: vi.fn(),
  },
}));

vi.mock('antd', () => ({
  message: { success: vi.fn(), error: vi.fn() },
}));

import { projectApi } from '../../src/services/projectApi';

describe('projectStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({
      projects: [],
      currentProject: null,
      loading: false,
      error: null,
    });
  });

  const sampleProject = {
    project_id: 'proj_1',
    name: '项目A',
    owner: 'u1',
    status: 'active',
    member_count: 3,
    document_count: 5,
    created_at: '2026-07-01T00:00:00',
    updated_at: '2026-07-30T00:00:00',
  };

  it('fetchProjects 获取项目列表成功', async () => {
    (projectApi.getProjects as ReturnType<typeof vi.fn>).mockResolvedValue({
      projects: [sampleProject],
      total: 1,
    });

    await useProjectStore.getState().fetchProjects();

    const state = useProjectStore.getState();
    expect(state.projects).toHaveLength(1);
    expect(state.projects[0].project_id).toBe('proj_1');
    expect(state.loading).toBe(false);
  });

  it('fetchProjects 失败应设置 error', async () => {
    (projectApi.getProjects as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Network error'));

    await useProjectStore.getState().fetchProjects();

    const state = useProjectStore.getState();
    expect(state.error).toBe('Network error');
    expect(state.loading).toBe(false);
  });

  it('setCurrentProject 通过 project_id 查找', () => {
    useProjectStore.setState({ projects: [sampleProject] });

    useProjectStore.getState().setCurrentProject('proj_1');

    const state = useProjectStore.getState();
    expect(state.currentProject?.name).toBe('项目A');
  });

  it('setCurrentProject 找不到项目时应为 null', () => {
    useProjectStore.getState().setCurrentProject('nonexistent');
    expect(useProjectStore.getState().currentProject).toBeNull();
  });

  it('createProject 成功应添加到列表', async () => {
    const newProject = { ...sampleProject, project_id: 'proj_2', name: '新项目' };
    (projectApi.createProject as ReturnType<typeof vi.fn>).mockResolvedValue(newProject);

    await useProjectStore.getState().createProject({ name: '新项目' });

    const state = useProjectStore.getState();
    expect(state.projects).toHaveLength(1);
    expect(state.projects[0].name).toBe('新项目');
  });

  it('deleteProject 成功应从列表移除', async () => {
    useProjectStore.setState({ projects: [sampleProject], currentProject: sampleProject });
    (projectApi.deleteProject as ReturnType<typeof vi.fn>).mockResolvedValue({ status: 'deleted', project_id: 'proj_1' });

    await useProjectStore.getState().deleteProject('proj_1');

    const state = useProjectStore.getState();
    expect(state.projects).toHaveLength(0);
    expect(state.currentProject).toBeNull();
  });
});
