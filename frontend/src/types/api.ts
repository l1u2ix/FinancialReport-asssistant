// ============================================================
// API 请求/响应类型定义 — 适配后端实际 API 契约
// ============================================================

import type { Project, Document, Session, HealthStatus, Citation } from './index';

// ── 通用分页响应 ──
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

// ── 认证相关 ──
export interface LoginRequest {
  username: string;
  password: string;
}

// [适配后端] 后端登录响应无 user 字段，用户信息编码在 JWT 中
export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface RefreshRequest {
  refresh_token: string;
}

// [适配后端] refresh 接口不返回新的 refresh_token
export interface RefreshResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface LogoutResponse {
  message: string;
}

// ── 项目相关 ──
// [适配后端] 创建项目只需 name 字段，无 description
export interface CreateProjectRequest {
  name: string;
}

// [待后端支持] 项目更新接口暂未实现
export interface UpdateProjectRequest {
  name?: string;
}

export interface ProjectListResponse {
  projects: Project[];
  total: number;
}

// [待后端支持] 成员管理 API 暂未实现
export interface AddMemberRequest {
  username: string;
  role: 'admin' | 'project_admin' | 'analyst' | 'readonly';
}

// ── 文档相关 ──
export interface DocumentUploadResponse {
  doc_id: string;
  task_chain_id: string;
  fingerprint: string;
  status: string;
  is_duplicate?: boolean;
}

export interface DocumentListResponse extends PaginatedResponse<Document> {}

// [适配后端] 使用 progress_pct 和 current_stage
export interface DocumentStatusResponse {
  doc_id: string;
  status: string;
  progress_pct: number;
  current_stage: string;
  error_message?: string;
  graph_quality_score?: number | null;
}

export interface DocumentDeleteResponse {
  status: string;
  doc_id: string;
}

// ── 对话相关 ──
export interface CreateSessionRequest {
  // 后端自动生成 session，前端无需传复杂参数
}

export interface SessionResponse {
  session_id: string;
  title: string;
  created_at: string;
  message_count: number;
}

export interface SessionListResponse {
  sessions: Session[];
}

export interface MessageListResponse {
  messages: SessionMessage[];
  session_id: string;
}

export interface SessionMessage {
  role: 'user' | 'assistant';
  content: string;
  timestamp?: string;
  /** [适配后端] 后端持久化 assistant 消息时附带引用（切换会话后仍可点击跳转） */
  citations?: Citation[];
}

// [适配后端] ChatQueryRequest 包含 session_id, question, project_id + 可选参数
export interface ChatQueryRequest {
  session_id: string;
  question: string;
  project_id: string;
  doc_ids?: string[];
  fiscal_year?: number;
}

export interface ChatQueryResponse {
  answer: string;
  citations: Citation[];
  intent: string;
  retrieval_latency_ms: number;
  llm_latency_ms: number;
  total_latency_ms: number;
  cache_hit: boolean;
}

export interface DeleteSessionResponse {
  status: string;
  session_id: string;
}

// ── 系统管理 ──
export interface HealthResponse extends HealthStatus {}

export interface LogQueryParams {
  lines?: number;
}

export interface LogResponse {
  lines: number;
  logs: string[];
}
