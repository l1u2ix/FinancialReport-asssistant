// ============================================================
// 对话专用类型定义
// ============================================================

import type { Citation, Session } from './index';

/**
 * SSE 流式消息回调集合
 */
export interface SSECallbacks {
  /** 收到一个 token 片段时调用 */
  onToken: (token: string) => void;
  /** [后端就绪后启用] 收到引用数据时调用 */
  onCitation: (citation: Citation) => void;
  /** 流式完成时调用 */
  onDone: (messageId: string) => void;
  /** 发生错误时调用 */
  onError?: (error: Error) => void;
}

/**
 * SSE 流式响应 Hook 的返回类型
 */
export interface UseSSEReturn {
  sendMessage: (
    sessionId: string,
    question: string,
    projectId: string,
    callbacks: SSECallbacks
  ) => Promise<void>;
  cancel: () => void;
  isStreaming: boolean;
}

/**
 * WebSocket 连接状态
 */
export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected';

/**
 * useWebSocket Hook 的返回类型
 */
export interface UseWebSocketReturn {
  progress: import('./index').UploadProgress | null;
  status: ConnectionStatus;
}

/**
 * 会话选择处理函数类型
 */
export type SessionSelectHandler = (session: Session) => void;

/**
 * 引用点击处理函数类型
 */
export type CitationClickHandler = (citation: Citation) => void;

/**
 * 查看原文处理函数类型
 */
export type ViewOriginalHandler = (docId: string, page: number) => void;

/**
 * 发送消息处理函数类型
 */
export type SendMessageHandler = (content: string) => void;

/**
 * 聊天消息临时 ID 前缀
 */
export const TEMP_MESSAGE_PREFIX = 'temp_';
