// ============================================================
// WebSocket 工具 — 文档解析进度
// [适配后端] WebSocket endpoint: /ws/v1/documents/{task_chain_id}/progress
// ============================================================

/**
 * 创建文档解析进度 WebSocket 连接
 * @param taskChainId 任务链 ID
 * @param onProgress 进度回调
 * @param onError 错误回调
 * @param onClose 关闭回调
 * @returns WebSocket 实例
 */
export function createProgressWebSocket(
  taskChainId: string,
  onProgress: (data: { task_chain_id: string; status: string; progress_pct: number; current_stage: string }) => void,
  onError?: (error: Event) => void,
  onClose?: (event: CloseEvent) => void
): WebSocket {
  // [适配后端] 路径使用 task_chain_id
  const wsBaseUrl = import.meta.env.VITE_WS_BASE_URL || '/ws/v1';
  // 处理可能的协议前缀：生产环境可能用 wss://
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  let wsUrl: string;

  if (wsBaseUrl.startsWith('ws')) {
    wsUrl = `${wsBaseUrl}/documents/${taskChainId}/progress`;
  } else {
    wsUrl = `${protocol}//${window.location.host}${wsBaseUrl}/documents/${taskChainId}/progress`;
  }

  const ws = new WebSocket(wsUrl);

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      onProgress(data);
    } catch (e) {
      console.error('Failed to parse WebSocket message:', e);
    }
  };

  ws.onerror = (event) => {
    console.error('WebSocket error:', event);
    onError?.(event);
  };

  ws.onclose = (event) => {
    onClose?.(event);
  };

  return ws;
}
