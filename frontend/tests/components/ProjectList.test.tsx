// ============================================================
// ProjectList 组件测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ProjectList from '../../src/components/dashboard/ProjectList';
import type { Project } from '../../src/types';

// ── Mock 数据 ──
const mockProjects: Project[] = [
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
  {
    project_id: 'proj_3',
    name: '财报分析项目',
    owner: 'admin',
    status: 'active',
    member_count: 8,
    document_count: 25,
    created_at: '2026-03-01T00:00:00Z',
    updated_at: '2026-07-15T00:00:00Z',
  },
];

// ── Tests ──
describe('ProjectList', () => {
  let onCreateProject: ReturnType<typeof vi.fn>;
  let onEnterProject: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    vi.clearAllMocks();
    onCreateProject = vi.fn();
    onEnterProject = vi.fn();
  });

  // ── 1. 空列表显示 Empty 组件 ──
  it('项目列表为空时应显示 Empty 占位组件', () => {
    render(
      <ProjectList
        projects={[]}
        onCreateProject={onCreateProject}
        onEnterProject={onEnterProject}
      />
    );

    // 显示空状态文本
    expect(screen.getByText('暂无项目，点击上方按钮新建')).toBeDefined();

    // 不应有项目卡片
    expect(screen.queryByText('项目 Alpha')).toBeNull();
    expect(screen.queryByText('份文档')).toBeNull();
  });

  // ── 2. 渲染项目卡片（含名称和文档数） ──
  it('应渲染项目卡片，显示项目名称和文档数', () => {
    render(
      <ProjectList
        projects={mockProjects}
        onCreateProject={onCreateProject}
        onEnterProject={onEnterProject}
      />
    );

    // 项目名称
    expect(screen.getByText('项目 Alpha')).toBeDefined();
    expect(screen.getByText('项目 Beta')).toBeDefined();
    expect(screen.getByText('财报分析项目')).toBeDefined();

    // 文档数
    expect(screen.getByText('12 份文档')).toBeDefined();
    expect(screen.getByText('7 份文档')).toBeDefined();
    expect(screen.getByText('25 份文档')).toBeDefined();

    // 成员数
    expect(screen.getByText('5 个成员')).toBeDefined();
    expect(screen.getByText('3 个成员')).toBeDefined();
    expect(screen.getByText('8 个成员')).toBeDefined();
  });

  // ── 3. 新建项目按钮调用 onCreateProject ──
  it('点击"新建项目"按钮应调用 onCreateProject', () => {
    render(
      <ProjectList
        projects={mockProjects}
        onCreateProject={onCreateProject}
        onEnterProject={onEnterProject}
      />
    );

    const createBtn = screen.getByText('新建项目');
    fireEvent.click(createBtn);

    expect(onCreateProject).toHaveBeenCalledTimes(1);
  });

  // ── 4. 点击项目卡片调用 onEnterProject ──
  it('点击项目卡片应调用 onEnterProject 并传入 project_id', () => {
    render(
      <ProjectList
        projects={mockProjects}
        onCreateProject={onCreateProject}
        onEnterProject={onEnterProject}
      />
    );

    // 点击第一个项目卡片
    const alphaCard = screen.getByText('项目 Alpha');
    fireEvent.click(alphaCard);

    expect(onEnterProject).toHaveBeenCalledWith('proj_1');

    // 点击第二个项目卡片
    const betaCard = screen.getByText('项目 Beta');
    fireEvent.click(betaCard);

    expect(onEnterProject).toHaveBeenCalledWith('proj_2');
    expect(onEnterProject).toHaveBeenCalledTimes(2);
  });

  // ── 5. 渲染多个项目 ──
  it('应正确渲染多个项目卡片', () => {
    render(
      <ProjectList
        projects={mockProjects}
        onCreateProject={onCreateProject}
        onEnterProject={onEnterProject}
      />
    );

    // 所有"进入项目"链接按钮应出现
    const enterBtns = screen.getAllByText('进入项目 →');
    expect(enterBtns.length).toBe(mockProjects.length);

    // 标题"我的项目"应显示
    expect(screen.getByText('我的项目')).toBeDefined();

    // 每张卡片都有 FolderOutlined 图标区域
    const folderIcons = document.querySelectorAll('.anticon-folder');
    expect(folderIcons.length).toBeGreaterThanOrEqual(1);
  });

  // ── 6. 空列表时也显示"新建项目"按钮 ──
  it('空列表时"新建项目"按钮仍可点击', () => {
    render(
      <ProjectList
        projects={[]}
        onCreateProject={onCreateProject}
        onEnterProject={onEnterProject}
      />
    );

    const createBtn = screen.getByText('新建项目');
    expect(createBtn).toBeDefined();
    fireEvent.click(createBtn);
    expect(onCreateProject).toHaveBeenCalledTimes(1);
  });
});
