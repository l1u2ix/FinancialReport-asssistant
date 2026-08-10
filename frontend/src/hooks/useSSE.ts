// ============================================================
// SSE 流式读取 Hook（对话流式回答）
// 使用 fetch + ReadableStream + AbortController
// [后端就绪后启用] citation 事件处理代码保留
// ============================================================

import { useState, useRef } from 'react';
import type { SSECallbacks, UseSSEReturn } from '../types/chat';

export function useSSE(): UseSSEReturn {
  const [isStreaming, setIsStreaming] = useState(false);
  const abortControllerRef = useRef<AbortController | null>(null);

  const sendMessage = async (
    sessionId: string,
    question: string,
    projectId: string,
    callbacks: SSECallbacks
  ) => {
    // 创建 AbortController
    abortControllerRef.current = new AbortController();
    setIsStreaming(true);

    try {
      const response = await fetch(
        `${import.meta.env.VITE_API_BASE_URL || '/api/v1'}/chat/query`,
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${localStorage.getItem('access_token')}`,
            'Accept': 'text/event-stream',
          },
          body: JSON.stringify({
            session_id: sessionId,
            question,
            project_id: projectId,
          }),
          signal: abortControllerRef.current.signal,
        }
      );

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
                // [后端就绪后启用] demo 模式不发送 citation 事件，代码保留处理逻辑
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
              // 忽略 JSON 解析错误
              console.error('Failed to parse SSE message:', jsonStr);
            }
          }
        }
      }
    } catch (error) {
      // DOMException.name === 'AbortError' 在 jsdom 中可能不继承 Error
      const errorName = (error instanceof Error || (typeof error === 'object' && error !== null && 'name' in error))
        ? (error as Error).name
        : undefined;
      if (errorName === 'AbortError') {
        // 用户主动取消，不处理
        return;
      }
      console.error('SSE error:', error);
      callbacks.onError?.(error instanceof Error ? error : new Error('Unknown error'));
    } finally {
      setIsStreaming(false);
    }
  };

  const cancel = () => {
    abortControllerRef.current?.abort();
    setIsStreaming(false);
  };

  return { sendMessage, cancel, isStreaming };
}
