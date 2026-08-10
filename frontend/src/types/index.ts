// ============================================================
// 核心类型定义 — 适配后端实际 API 契约
// ============================================================

// ── 用户认证 ──
// [适配后端] 后端登录接口不返回 user 对象，用户信息需从 JWT payload 解析
export interface User {
  user_id: string;
  username: string;
  role: 'admin' | 'project_admin' | 'analyst' | 'readonly';
  project_ids: string[];
  permissions: string[];
}

export interface AuthTokens {
  access_token: string;
  refresh_token: string;
}

// ── 项目 ──
// [适配后端] 后端无 description 字段，使用 project_id 而非 id
export interface Project {
  project_id: string;
  name: string;
  owner: string;
  status: string;
  member_count: number;
  document_count: number;
  created_at: string;
  updated_at: string;
}

// 成员管理 [待后端支持] — 后端暂无成员管理 API
export interface Member {
  user_id: string;
  username: string;
  email: string;
  role: 'admin' | 'project_admin' | 'analyst' | 'readonly';
  joined_at: string;
}

// ── 文档 ──
// [适配后端] 使用 doc_id、task_chain_id、progress_pct
export type DocumentStatus =
  | 'uploaded'
  | 'queued'
  | 'processing'   // [适配后端] 初始处理状态
  | 'parsing'
  | 'chunking'
  | 'indexing'
  | 'completed'
  | 'failed'
  | 'soft_deleted';

export interface Document {
  doc_id: string;
  filename: string;
  file_size: number;
  status: DocumentStatus;
  progress_pct: number; // 0-100 [适配后端] 后端使用 progress_pct 而非 progress
  project_id: string;
  task_chain_id: string;
  created_at: string;
  updated_at: string;
  page_count?: number;
  error_message?: string | null;
}

// ── 对话 ──
// [适配后端] 使用 session_id 而非 id
export interface Session {
  session_id: string;
  title: string;
  created_at: string;
  message_count: number;
}

export interface Message {
  id: string;
  session_id: string;
  role: 'user' | 'assistant';
  content: string;
  citations: Citation[];
  created_at: string;
}

export interface Citation {
  index: number;
  doc_id: string;
  doc_title: string;
  page_num: number;
  snippet: string;
}

// ── 系统监控 ──
// [适配后端] 后端实际结构：{overall, components: [{name, healthy, latency_ms, detail}], system_memory_pct, ...}
export interface ComponentStatus {
  name: string;
  healthy: boolean;
  latency_ms: number;
  detail: string;
}

export interface HealthStatus {
  overall: 'healthy' | 'degraded' | 'unhealthy';
  components: ComponentStatus[];
  system_memory_pct: number;
  gpu_vram_used_mb: number;
  gpu_vram_total_mb: number;
  disk_free_gb: number;
}

export interface LogEntry {
  timestamp: string;
  level: 'DEBUG' | 'INFO' | 'WARN' | 'ERROR';
  service: string;
  message: string;
  trace_id?: string;
}

// ── WebSocket 进度 ──
// [适配后端] 使用 task_chain_id 而非 task_id，progress_pct 而非 progress
export interface UploadProgress {
  task_chain_id: string;
  doc_id: string;
  status: DocumentStatus;
  progress_pct: number;
  current_stage: string;
  message?: string;
}

// ── SSE 消息 ──
// [后端就绪后启用] citation 类型在后端 demo 模式不发送，代码保留处理逻辑
export interface SSEMessage {
  type: 'token' | 'citation' | 'done';
  content?: string;
  index?: number;
  doc_id?: string;
  page?: number;
  snippet?: string;
  message_id?: string;
  doc_name?: string;
}

// ── UI 通知 ──
export interface Notification {
  id: string;
  type: 'success' | 'error' | 'info' | 'warning';
  message: string;
  duration?: number;
}
