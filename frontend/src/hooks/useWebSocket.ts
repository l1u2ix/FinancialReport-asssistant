// ============================================================
// WebSocket 连接 Hook（文档解析进度）
// [适配后端] 端点：/ws/v1/documents/{task_chain_id}/progress
// ============================================================

import { useState, useEffect, useRef } from 'react';
import type { UploadProgress } from '../types';
import type { ConnectionStatus } from '../types/chat';
import { useDocumentStore } from '../stores/documentStore';

const MAX_RECONNECT_COUNT = 5;

export function useWebSocket(taskChainId: string | null) {
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [status, setStatus] = useState<ConnectionStatus>('connecting');
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const reconnectCountRef = useRef(0);

  useEffect(() => {
    if (!taskChainId) {
      return;
    }

    const connect = () => {
      // [适配后端] 路径使用 task_chain_id
      const wsBaseUrl = import.meta.env.VITE_WS_BASE_URL || '/ws/v1';

      // 构建 WebSocket URL
      let wsUrl: string;
      if (wsBaseUrl.startsWith('ws')) {
        wsUrl = `${wsBaseUrl}/documents/${taskChainId}/progress`;
      } else {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        wsUrl = `${protocol}//${window.location.host}${wsBaseUrl}/documents/${taskChainId}/progress`;
      }

      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      // 连接成功
      ws.onopen = () => {
        setStatus('connected');
        reconnectCountRef.current = 0; // 重置重连计数
      };

      // 接收消息
      ws.onmessage = (event) => {
        try {
          const data: UploadProgress = JSON.parse(event.data);
          setProgress(data);

          // 同时更新 documentStore 中的进度
          const { updateProgress } = useDocumentStore.getState();
          updateProgress(taskChainId, data);
        } catch (error) {
          console.error('Failed to parse WebSocket message:', error);
        }
      };

      // 连接关闭 — 指数退避重连
      ws.onclose = () => {
        setStatus('disconnected');

        if (reconnectCountRef.current < MAX_RECONNECT_COUNT) {
          const delay = Math.min(1000 * Math.pow(2, reconnectCountRef.current), 30000);
          reconnectTimeoutRef.current = setTimeout(() => {
            reconnectCountRef.current++;
            connect();
          }, delay);
        }
      };

      // 连接错误
      ws.onerror = () => {
        console.error('WebSocket error for taskChainId:', taskChainId);
      };
    };

    connect();

    // 清理函数
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
        reconnectTimeoutRef.current = null;
      }
      reconnectCountRef.current = 0;
    };
  }, [taskChainId]);

  return { progress, status };
}
