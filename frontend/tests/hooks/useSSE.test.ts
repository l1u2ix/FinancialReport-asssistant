// ============================================================
// useSSE Hook 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useSSE } from '../../src/hooks/useSSE';
import type { Citation } from '../../src/types';

// localStorage mock
const store: Record<string, string> = {};
Object.defineProperty(globalThis, 'localStorage', {
  value: {
    getItem: vi.fn((key: string) => store[key] ?? null),
    setItem: vi.fn((key: string, value: string) => { store[key] = value; }),
    removeItem: vi.fn(),
    clear: vi.fn(),
  },
  writable: true,
});

describe('useSSE', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('初始状态 isStreaming 应为 false', () => {
    const { result } = renderHook(() => useSSE());
    expect(result.current.isStreaming).toBe(false);
  });

  it('sendMessage 应正确接收 token 流', async () => {
    const mockReader = {
      read: vi.fn()
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode('data: {"type":"token","content":"根据"}\n\n'),
        })
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode('data: {"type":"token","content":"分析"}\n\n'),
        })
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode('data: {"type":"done","message_id":"msg_123"}\n\n'),
        })
        .mockResolvedValueOnce({ done: true, value: undefined }),
    };

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      body: { getReader: () => mockReader },
    }));

    const { result } = renderHook(() => useSSE());

    const tokens: string[] = [];
    let doneId = '';

    await act(async () => {
      await result.current.sendMessage('sess_1', '问题', 'proj_1', {
        onToken: (t) => tokens.push(t),
        onCitation: () => {},
        onDone: (id) => { doneId = id; },
      });
    });

    expect(tokens).toEqual(['根据', '分析']);
    expect(doneId).toBe('msg_123');
    expect(result.current.isStreaming).toBe(false);
  });

  it('sendMessage 应正确处理 citation 事件', async () => {
    const mockReader = {
      read: vi.fn()
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode(
            'data: {"type":"citation","index":1,"doc_id":"doc_1","doc_name":"年报","page":23,"snippet":"引用片段"}\n\n'
          ),
        })
        .mockResolvedValueOnce({ done: true, value: undefined }),
    };

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      body: { getReader: () => mockReader },
    }));

    const { result } = renderHook(() => useSSE());

    const citations: Citation[] = [];

    await act(async () => {
      await result.current.sendMessage('sess_1', 'q', 'proj_1', {
        onToken: () => {},
        onCitation: (c) => citations.push(c),
        onDone: () => {},
      });
    });

    expect(citations).toHaveLength(1);
    expect(citations[0].index).toBe(1);
    expect(citations[0].doc_id).toBe('doc_1');
  });

  it('sendMessage 应处理 done 事件（无 message_id）', async () => {
    const mockReader = {
      read: vi.fn()
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode('data: {"type":"done"}\n\n'),
        })
        .mockResolvedValueOnce({ done: true, value: undefined }),
    };

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      body: { getReader: () => mockReader },
    }));

    const { result } = renderHook(() => useSSE());
    let doneId = '';

    await act(async () => {
      await result.current.sendMessage('sess_1', 'q', 'proj_1', {
        onToken: () => {},
        onCitation: () => {},
        onDone: (id) => { doneId = id; },
      });
    });

    expect(doneId).toContain('msg_');
  });

  it('cancel 应中断请求', async () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {}))); // 永不 resolve

    const { result } = renderHook(() => useSSE());

    // 开始发送（不 await，因为不会 resolve）
    act(() => {
      result.current.sendMessage('sess_1', 'q', 'proj_1', {
        onToken: () => {},
        onCitation: () => {},
        onDone: () => {},
      });
    });

    // 取消
    act(() => {
      result.current.cancel();
    });

    expect(result.current.isStreaming).toBe(false);
  });

  it('HTTP 错误应触发 onError 回调', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
    }));

    const { result } = renderHook(() => useSSE());
    let caughtError: Error | undefined;

    await act(async () => {
      await result.current.sendMessage('sess_1', 'q', 'proj_1', {
        onToken: () => {},
        onCitation: () => {},
        onDone: () => {},
        onError: (e) => { caughtError = e; },
      });
    });

    expect(caughtError).toBeDefined();
    expect(result.current.isStreaming).toBe(false);
  });

  it('AbortError 不应触发 onError 回调', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('Aborted', 'AbortError')));

    const { result } = renderHook(() => useSSE());
    let caughtError: Error | undefined;

    await act(async () => {
      await result.current.sendMessage('sess_1', 'q', 'proj_1', {
        onToken: () => {},
        onCitation: () => {},
        onDone: () => {},
        onError: (e) => { caughtError = e; },
      });
    });

    expect(caughtError).toBeUndefined();
    expect(result.current.isStreaming).toBe(false);
  });

  it('缓冲区中不完整的 SSE 数据应正确缓存', async () => {
    // 将一行 SSE 数据分两次发送，测试缓冲区逻辑
    const mockReader = {
      read: vi.fn()
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode('data: {"type":"token","con'),
        })
        .mockResolvedValueOnce({
          done: false,
          value: new TextEncoder().encode('tent":"hello"}\n\n'),
        })
        .mockResolvedValueOnce({ done: true, value: undefined }),
    };

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      body: { getReader: () => mockReader },
    }));

    const { result } = renderHook(() => useSSE());
    const tokens: string[] = [];

    await act(async () => {
      await result.current.sendMessage('sess_1', 'q', 'proj_1', {
        onToken: (t) => tokens.push(t),
        onCitation: () => {},
        onDone: () => {},
      });
    });

    expect(tokens).toEqual(['hello']);
  });
});
