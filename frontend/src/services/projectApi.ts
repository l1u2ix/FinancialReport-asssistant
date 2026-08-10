// ============================================================
// 项目 API
// [适配后端] 无 PUT 更新接口、无成员管理接口
// ============================================================

import api from './api';
import type {
  CreateProjectRequest,
  ProjectListResponse,
} from '../types/api';
import type { Project } from '../types/index';

/**
 * 获取项目列表
 */
export async function getProjects(): Promise<ProjectListResponse> {
  const response = await api.get<ProjectListResponse>('/projects');
  return response.data;
}

/**
 * 创建项目
 * [适配后端] 只需 name 字段，无 description
 */
export async function createProject(data: CreateProjectRequest): Promise<Project> {
  const response = await api.post<Project>('/projects', data);
  return response.data;
}

/**
 * 获取项目详情
 */
export async function getProject(projectId: string): Promise<Project> {
  const response = await api.get<Project>(`/projects/${projectId}`);
  return response.data;
}

/**
 * 删除项目
 */
export async function deleteProject(projectId: string): Promise<{ status: string; project_id: string }> {
  const response = await api.delete<{ status: string; project_id: string }>(`/projects/${projectId}`);
  return response.data;
}

export const projectApi = { getProjects, createProject, getProject, deleteProject };
