// ============================================================
// 对话状态管理 (chatStore)
// [适配后端] 使用 session_id，SSE streaming
// ============================================================

import { create } from 'zustand';
import { chatApi } from '../services/chatApi';
import type { Session, Message, Citation } from '../types';
import { message } from 'antd';

interface ChatState {
  sessions: Session[];
  currentSession: Session | null;
  messages: Message[];
  isStreaming: boolean;
  streamingContent: string;
  citations: Map<string, Citation[]>; // messageId -> Citation[]
  /** 当前正在流式生成的消息临时 id（用于流结束后将引用关联到正式 assistant 消息） */
  activeStreamMessageId: string | null;
  loading: boolean;
  error: string | null;

  // 方法
  fetchSessions: () => Promise<void>;
  createSession: () => Promise<void>;
  deleteSession: (sessionId: string) => Promise<void>;
  sendMessage: (sessionId: string, content: string, projectId: string) => Promise<void>;
  appendStreamToken: (token: string) => void;
  addCitation: (messageId: string, citation: Citation) => void;
  setCurrentSession: (session: Session | null) => void;
  setMessages: (messages: Message[]) => void;
  finishStreaming: (messageId: string) => void;
}

export const useChatStore = create<ChatState>((set, get) => ({
  sessions: [],
  currentSession: null,
  messages: [],
  isStreaming: false,
  streamingContent: '',
  citations: new Map(),
  activeStreamMessageId: null,
  loading: false,
  error: null,

  // 获取会话列表
  fetchSessions: async () => {
    set({ loading: true, error: null });
    try {
      const response = await chatApi.getSessions();
      // [适配后端] sessions 数组在 {sessions: [...]} 中
      set({
        sessions: response.sessions || [],
        loading: false,
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '获取会话列表失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 创建会话
  createSession: async () => {
    set({ loading: true, error: null });
    try {
      const newSession = await chatApi.createSession();
      set((state) => ({
        sessions: [newSession, ...state.sessions],
        currentSession: newSession,
        messages: [], // 清空消息
        loading: false,
      }));
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '创建会话失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 删除会话
  deleteSession: async (sessionId) => {
    set({ loading: true, error: null });
    try {
      await chatApi.deleteSession(sessionId);

      // [适配后端] 使用 session_id 匹配
      set((state) => ({
        sessions: state.sessions.filter(s => s.session_id !== sessionId),
        currentSession: state.currentSession?.session_id === sessionId ? null : state.currentSession,
        messages: state.currentSession?.session_id === sessionId ? [] : state.messages,
        loading: false,
      }));

      message.success('会话删除成功');
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '删除会话失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 发送消息（SSE 流式）
  sendMessage: async (sessionId, content, projectId) => {
    // 1. 添加用户消息到列表
    const userMessage: Message = {
      id: `temp_${Date.now()}`,
      session_id: sessionId,
      role: 'user',
      content,
      citations: [],
      created_at: new Date().toISOString(),
    };

    set((state) => ({
      messages: [...state.messages, userMessage],
      isStreaming: true,
      streamingContent: '',
      activeStreamMessageId: userMessage.id,
    }));

    // 2. 存储临时消息 ID 用于引用关联
    const tempMessageId = userMessage.id;

    // 3. 调用 SSE API
    chatApi.sendMessageSSE(
      { session_id: sessionId, question: content, project_id: projectId },
      {
        onToken: (token) => get().appendStreamToken(token),
        onCitation: (citation) => {
          // [后端就绪后启用] 为临时消息 ID 添加引用
          get().addCitation(tempMessageId, citation);
        },
        onDone: (messageId) => get().finishStreaming(messageId),
        onError: () => {
          set({ isStreaming: false, streamingContent: '' });
          message.error('发送消息失败');
        },
      }
    );
  },

  // 追加流式 Token
  appendStreamToken: (token) => {
    set((state) => ({
      streamingContent: state.streamingContent + token,
    }));
  },

  // 添加引用
  addCitation: (messageId, citation) => {
    set((state) => {
      const newCitations = new Map(state.citations);
      const existing = newCitations.get(messageId) || [];
      newCitations.set(messageId, [...existing, citation]);
      return { citations: newCitations };
    });
  },

  // 设置当前会话
  setCurrentSession: (session) => {
    set({ currentSession: session, messages: [], streamingContent: '' });
  },

  // 设置消息列表
  setMessages: (messages) => {
    set({ messages });
  },

  // 完成流式，将流式内容转为正式 assistant 消息
  finishStreaming: (messageId) => {
    const { streamingContent, citations, activeStreamMessageId } = get();

    // [修复] 引用在流式期间存在 activeStreamMessageId（用户消息临时 id）下，
    // 而 done 事件返回的 messageId 是新的 msg_xxx —— 用 activeStreamMessageId
    // 取引用，正确关联到正式的 assistant 消息，否则 citations 恒为空导致点击无反应。
    const citationKey = activeStreamMessageId || messageId;

    // 创建正式的 assistant 消息
    const assistantMessage: Message = {
      id: messageId,
      session_id: get().currentSession?.session_id || '',
      role: 'assistant',
      content: streamingContent,
      citations: citations.get(citationKey) || [],
      created_at: new Date().toISOString(),
    };

    set((state) => ({
      messages: [...state.messages, assistantMessage],
      isStreaming: false,
      streamingContent: '',
      citations: new Map(), // 清空引用
      activeStreamMessageId: null,
    }));
  },
}));
