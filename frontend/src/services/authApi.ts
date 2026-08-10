// ============================================================
// 认证 API — login, refresh, logout
// [适配后端] 登录响应无 user 字段，用户信息编码在 JWT 中
// ============================================================

import api from './api';
import type { LoginRequest, LoginResponse, RefreshRequest, RefreshResponse, LogoutResponse } from '../types/api';

/**
 * 用户登录
 * [适配后端] 响应不含 user 对象，user 信息需从 JWT payload 解析
 */
export async function login(data: LoginRequest): Promise<LoginResponse> {
  const response = await api.post<LoginResponse>('/auth/login', data);
  return response.data;
}

/**
 * 刷新 Token
 * [适配后端] refresh 接口只返回新的 access_token，不返回新的 refresh_token
 */
export async function refresh(data: RefreshRequest): Promise<RefreshResponse> {
  const response = await api.post<RefreshResponse>('/auth/refresh', data);
  return response.data;
}

/**
 * 用户登出
 */
export async function logout(): Promise<LogoutResponse> {
  const response = await api.post<LogoutResponse>('/auth/logout');
  return response.data;
}

export const authApi = { login, refresh, logout };
