// ============================================================
// chatStore 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useChatStore } from '../../src/stores/chatStore';

// Mock chat API
let mockAbortController: AbortController;
vi.mock('../../src/services/chatApi', () => ({
  chatApi: {
    getSessions: vi.fn(),
    createSession: vi.fn(),
    deleteSession: vi.fn(),
    getMessages: vi.fn(),
    sendMessage: vi.fn(),
    sendMessageSSE: vi.fn((_req, callbacks) => {
      mockAbortController = new AbortController();
      // 模拟 SSE 流：发送 token + citation + done
      callbacks.onToken('根据');
      callbacks.onCitation({ index: 1, doc_id: 'doc_1', doc_title: '报告', page_num: 23, snippet: '片段' });
      callbacks.onToken('分析');
      callbacks.onDone('msg_final_1');
      return mockAbortController;
    }),
  },
}));

vi.mock('antd', () => ({
  message: { success: vi.fn(), error: vi.fn() },
}));

import { chatApi } from '../../src/services/chatApi';

describe('chatStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    useChatStore.setState({
      sessions: [],
      currentSession: null,
      messages: [],
      isStreaming: false,
      streamingContent: '',
      citations: new Map(),
      activeStreamMessageId: null,
      loading: false,
      error: null,
    });
  });

  const sampleSession = {
    session_id: 'sess_1',
    title: 'Test Chat',
    created_at: '2026-07-30T00:00:00',
    message_count: 3,
  };

  it('fetchSessions 获取会话列表成功', async () => {
    (chatApi.getSessions as ReturnType<typeof vi.fn>).mockResolvedValue({
      sessions: [sampleSession],
    });

    await useChatStore.getState().fetchSessions();

    const state = useChatStore.getState();
    expect(state.sessions).toHaveLength(1);
    expect(state.sessions[0].session_id).toBe('sess_1');
  });

  it('createSession 创建会话成功', async () => {
    (chatApi.createSession as ReturnType<typeof vi.fn>).mockResolvedValue(sampleSession);

    await useChatStore.getState().createSession();

    const state = useChatStore.getState();
    expect(state.sessions).toHaveLength(1);
    expect(state.currentSession?.session_id).toBe('sess_1');
    expect(state.messages).toHaveLength(0); // 清空消息
  });

  it('deleteSession 删除当前会话应清空消息', async () => {
    useChatStore.setState({
      sessions: [sampleSession],
      currentSession: sampleSession,
      messages: [{ id: 'm1', session_id: 'sess_1', role: 'user', content: 'hi', citations: [], created_at: '' }],
    });
    (chatApi.deleteSession as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: 'deleted',
      session_id: 'sess_1',
    });

    await useChatStore.getState().deleteSession('sess_1');

    const state = useChatStore.getState();
    expect(state.sessions).toHaveLength(0);
    expect(state.currentSession).toBeNull();
    expect(state.messages).toHaveLength(0);
  });

  it('sendMessage 应添加用户消息并开启 streaming', async () => {
    useChatStore.setState({ currentSession: sampleSession });

    await useChatStore.getState().sendMessage('sess_1', '测试问题', 'proj_1');

    const state = useChatStore.getState();
    // 应包含用户消息和 assistant 消息
    expect(state.messages.length).toBeGreaterThanOrEqual(1);
    const userMsg = state.messages.find(m => m.role === 'user');
    expect(userMsg?.content).toBe('测试问题');
  });

  it('appendStreamToken 应追加 streaming 内容', () => {
    useChatStore.getState().appendStreamToken('Hello');
    useChatStore.getState().appendStreamToken(' World');

    expect(useChatStore.getState().streamingContent).toBe('Hello World');
  });

  it('addCitation 应添加引用到 Map', () => {
    const citation = { index: 1, doc_id: 'd1', doc_title: '报告', page_num: 23, snippet: '片段' };

    useChatStore.getState().addCitation('msg_1', citation);

    const citations = useChatStore.getState().citations.get('msg_1');
    expect(citations).toHaveLength(1);
    expect(citations![0].doc_id).toBe('d1');
  });

  it('setCurrentSession 应清空消息和 streaming', () => {
    useChatStore.setState({ streamingContent: 'test', messages: [{ id: 'm1', session_id: 's1', role: 'user', content: 'x', citations: [], created_at: '' }] });

    useChatStore.getState().setCurrentSession(sampleSession);

    const state = useChatStore.getState();
    expect(state.currentSession?.session_id).toBe('sess_1');
    expect(state.messages).toHaveLength(0);
    expect(state.streamingContent).toBe('');
  });

  it('finishStreaming 应创建 assistant 消息并重置 streaming', () => {
    useChatStore.setState({
      currentSession: sampleSession,
      messages: [{ id: 'm_user', session_id: 'sess_1', role: 'user', content: 'q', citations: [], created_at: '' }],
      streamingContent: '这是回答',
      isStreaming: true,
    });

    useChatStore.getState().finishStreaming('msg_final');

    const state = useChatStore.getState();
    expect(state.isStreaming).toBe(false);
    expect(state.streamingContent).toBe('');
    // 应有 assistant 消息
    const assistantMsg = state.messages.find(m => m.role === 'assistant');
    expect(assistantMsg).toBeDefined();
    expect(assistantMsg?.content).toBe('这是回答');
    expect(assistantMsg?.id).toBe('msg_final');
  });

  it('SSE 流式引用应正确关联到正式 assistant 消息（修复 id 不匹配）', async () => {
    useChatStore.setState({ currentSession: sampleSession });

    // sendMessage 触发 SSE mock：token + citation + done
    await useChatStore.getState().sendMessage('sess_1', '问题', 'proj_1');

    const state = useChatStore.getState();
    const assistantMsg = state.messages.find(m => m.role === 'assistant');

    // 关键断言：citation 通过 activeStreamMessageId 桥接，关联到 assistant 消息
    expect(assistantMsg).toBeDefined();
    expect(assistantMsg?.citations).toHaveLength(1);
    expect(assistantMsg?.citations[0].doc_id).toBe('doc_1');
    expect(assistantMsg?.citations[0].page_num).toBe(23);
  });
});
