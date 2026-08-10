// ============================================================
// 项目状态管理 (projectStore)
// [适配后端] 无 updateProject、无成员管理接口
// [适配后端] 使用 project_id 而非 id
// ============================================================

import { create } from 'zustand';
import { projectApi } from '../services/projectApi';
import type { Project } from '../types';
import { message } from 'antd';

interface ProjectState {
  projects: Project[];
  currentProject: Project | null;
  loading: boolean;
  error: string | null;

  // 方法
  fetchProjects: () => Promise<void>;
  setCurrentProject: (projectId: string) => void;
  createProject: (data: { name: string }) => Promise<void>; // [适配后端] 只需 name
  deleteProject: (projectId: string) => Promise<void>;
}

export const useProjectStore = create<ProjectState>((set, get) => ({
  projects: [],
  currentProject: null,
  loading: false,
  error: null,

  // 获取项目列表
  fetchProjects: async () => {
    set({ loading: true, error: null });
    try {
      const response = await projectApi.getProjects();
      set({
        projects: response.projects,
        loading: false,
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '获取项目列表失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 设置当前项目（通过 projectId 查找）
  // [适配后端] 使用 project_id 匹配
  setCurrentProject: (projectId: string) => {
    const { projects } = get();
    const project = projects.find(p => p.project_id === projectId) || null;
    set({ currentProject: project });
  },

  // 创建项目
  // [适配后端] 只需 name 字段，无 description
  createProject: async (data) => {
    set({ loading: true, error: null });
    try {
      const newProject = await projectApi.createProject(data);
      set((state) => ({
        projects: [...state.projects, newProject],
        loading: false,
      }));
      message.success('项目创建成功');
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '创建项目失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 删除项目
  deleteProject: async (projectId) => {
    set({ loading: true, error: null });
    try {
      await projectApi.deleteProject(projectId);
      // [适配后端] 使用 project_id 匹配
      set((state) => ({
        projects: state.projects.filter(p => p.project_id !== projectId),
        currentProject: state.currentProject?.project_id === projectId ? null : state.currentProject,
        loading: false,
      }));
      message.success('项目删除成功');
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '删除项目失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },
}));
