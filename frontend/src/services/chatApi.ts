// ============================================================
// 对话 API
// [适配后端] SSE 流式使用 fetch + ReadableStream，非 Axios
// ============================================================

import api from './api';
import type {
  SessionListResponse,
  SessionResponse,
  MessageListResponse,
  ChatQueryResponse,
  DeleteSessionResponse,
  ChatQueryRequest,
} from '../types/api';
import type { SSECallbacks } from '../types/chat';

/**
 * 获取会话列表
 */
export async function getSessions(): Promise<SessionListResponse> {
  const response = await api.get<SessionListResponse>('/chat/sessions');
  return response.data;
}

/**
 * 创建新会话
 */
export async function createSession(): Promise<SessionResponse> {
  const response = await api.post<SessionResponse>('/chat/sessions');
  return response.data;
}

/**
 * 删除会话
 */
export async function deleteSession(sessionId: string): Promise<DeleteSessionResponse> {
  const response = await api.delete<DeleteSessionResponse>(`/chat/sessions/${sessionId}`);
  return response.data;
}

/**
 * 获取会话消息历史
 */
export async function getMessages(sessionId: string): Promise<MessageListResponse> {
  const response = await api.get<MessageListResponse>(`/chat/sessions/${sessionId}/messages`);
  return response.data;
}

/**
 * 发送消息（SSE 流式）
 * 使用 fetch + ReadableStream（不是 Axios），支持 SSE 流式读取
 *
 * @param request 请求参数 {session_id, question, project_id}
 * @param callbacks 回调 {onToken, onCitation, onDone, onError}
 * @returns AbortController 用于取消请求
 */
export function sendMessageSSE(
  request: ChatQueryRequest,
  callbacks: SSECallbacks
): AbortController {
  const abortController = new AbortController();
  const baseUrl = import.meta.env.VITE_API_BASE_URL || '/api/v1';
  const token = localStorage.getItem('access_token');

  // 异步执行 SSE 请求
  (async () => {
    try {
      const response = await fetch(`${baseUrl}/chat/query`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': token ? `Bearer ${token}` : '',
          'Accept': 'text/event-stream',
        },
        body: JSON.stringify(request),
        signal: abortController.signal,
      });

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const reader = response.body?.getReader();
      if (!reader) {
        throw new Error('Response body is not readable');
      }

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        // 解码并追加到缓冲区
        buffer += decoder.decode(value, { stream: true });

        // 按行分割
        const lines = buffer.split('\n');
        buffer = lines.pop() || ''; // 保留最后一个不完整的行

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            const jsonStr = line.slice(6).trim();
            if (!jsonStr) continue;

            try {
              const data = JSON.parse(jsonStr);

              // 根据消息类型分发处理
              if (data.type === 'token') {
                callbacks.onToken(data.content);
              } else if (data.type === 'citation') {
                // [后端就绪后启用] demo 模式不发送 citation，代码保留处理逻辑
                callbacks.onCitation({
                  index: data.index,
                  doc_id: data.doc_id || '',
                  doc_title: data.doc_name || '',
                  page_num: data.page || 0,
                  snippet: data.snippet || '',
                });
              } else if (data.type === 'done') {
                callbacks.onDone(data.message_id || `msg_${Date.now()}`);
              }
            } catch {
              // 忽略解析错误，继续处理下一行
              console.error('Failed to parse SSE message:', jsonStr);
            }
          }
        }
      }
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') {
        // 用户主动取消，不处理
        return;
      }
      console.error('SSE error:', error);
      callbacks.onError?.(error instanceof Error ? error : new Error('Unknown error'));
    }
  })();

  return abortController;
}

/**
 * 发送消息（非流式 JSON 响应）
 */
export async function sendMessage(
  request: ChatQueryRequest
): Promise<ChatQueryResponse> {
  const response = await api.post<ChatQueryResponse>('/chat/query', request);
  return response.data;
}

export const chatApi = { getSessions, createSession, deleteSession, getMessages, sendMessage, sendMessageSSE };
