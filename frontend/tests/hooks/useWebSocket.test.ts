// ============================================================
// useWebSocket Hook 测试
// ============================================================
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor, act } from '@testing-library/react';
import { useWebSocket } from '../../src/hooks/useWebSocket';
import { useDocumentStore } from '../../src/stores/documentStore';

// Mock WebSocket
class MockWebSocket {
  static instances: MockWebSocket[] = [];
  url: string;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: ((error: Event) => void) | null = null;
  readyState: number = 0;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instances.push(this);
  }

  close() {
    this.readyState = 3;
    this.onclose?.();
  }

  simulateOpen() { this.onopen?.(); }
  simulateMessage(data: object) { this.onmessage?.({ data: JSON.stringify(data) }); }
  simulateClose() { this.onclose?.(); }
}
(MockWebSocket as unknown as { CONNECTING: number; OPEN: number }).CONNECTING = 0;
(MockWebSocket as unknown as { CONNECTING: number; OPEN: number }).OPEN = 1;

vi.stubGlobal('WebSocket', MockWebSocket);

describe('useWebSocket', () => {
  beforeEach(() => {
    MockWebSocket.instances = [];
    vi.clearAllMocks();
    useDocumentStore.setState({ documents: [], total: 0, loading: false, error: null, uploadProgress: new Map() });
  });

  afterEach(() => {
    vi.clearAllTimers();
  });

  it('没有 taskChainId 时不应创建连接', () => {
    const { result } = renderHook(() => useWebSocket(null));
    expect(result.current.status).toBe('connecting');
    expect(MockWebSocket.instances).toHaveLength(0);
  });

  it('有 taskChainId 时应创建 WebSocket 连接', () => {
    renderHook(() => useWebSocket('chain_test_1'));
    expect(MockWebSocket.instances).toHaveLength(1);
    expect(MockWebSocket.instances[0].url).toContain('chain_test_1');
  });

  it('连接成功后 status 应变为 connected', async () => {
    const { result } = renderHook(() => useWebSocket('chain_test_1'));

    act(() => {
      MockWebSocket.instances[0].simulateOpen();
    });

    await waitFor(() => {
      expect(result.current.status).toBe('connected');
    });
  });

  it('应正确接收进度消息', async () => {
    const { result } = renderHook(() => useWebSocket('chain_test_1'));

    act(() => {
      MockWebSocket.instances[0].simulateOpen();
    });

    const progressData = {
      task_chain_id: 'chain_test_1',
      doc_id: 'doc_456',
      status: 'parsing',
      progress_pct: 45.5,
      current_stage: 'PDF解析中',
    };

    act(() => {
      MockWebSocket.instances[0].simulateMessage(progressData);
    });

    await waitFor(() => {
      expect(result.current.progress?.doc_id).toBe('doc_456');
      expect(result.current.progress?.progress_pct).toBe(45.5);
    });
  });

  it('连接关闭应触发断线重连', async () => {
    vi.useFakeTimers();
    renderHook(() => useWebSocket('chain_test_1'));

    act(() => {
      MockWebSocket.instances[0].simulateOpen();
      MockWebSocket.instances[0].simulateClose();
    });

    // 等待重连定时器
    act(() => {
      vi.advanceTimersByTime(1500);
    });

    // 应创建第二个连接（重连）
    expect(MockWebSocket.instances.length).toBeGreaterThanOrEqual(2);
    vi.useRealTimers();
  });

  it('卸载时应关闭 WebSocket', () => {
    const { unmount } = renderHook(() => useWebSocket('chain_test_1'));
    const ws = MockWebSocket.instances[0];
    const closeSpy = vi.spyOn(ws, 'close');

    unmount();

    expect(closeSpy).toHaveBeenCalled();
  });
});
