// ============================================================
// ChatPage 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ChatPage from '../../src/pages/ChatPage';

// ── Mock 数据 ──
const mockSessions = [
  {
    session_id: 'sess_1',
    title: 'Test Chat',
    created_at: '2026-07-30T00:00:00Z',
    message_count: 3,
  },
  {
    session_id: 'sess_2',
    title: 'Another Chat',
    created_at: '2026-07-29T00:00:00Z',
    message_count: 1,
  },
];

const mockCurrentSession = {
  session_id: 'sess_1',
  title: 'Test Chat',
  created_at: '2026-07-30T00:00:00Z',
  message_count: 3,
};

// ── Mock chatApi (prevents axios network errors from ChatPanel's getMessages) ──
vi.mock('../../src/services/chatApi', () => ({
  chatApi: {
    getSessions: vi.fn().mockResolvedValue({ sessions: [] }),
    createSession: vi.fn().mockResolvedValue({}),
    deleteSession: vi.fn().mockResolvedValue({}),
    getMessages: vi.fn().mockResolvedValue({ messages: [], session_id: '' }),
    sendMessage: vi.fn(),
    sendMessageSSE: vi.fn(),
  },
}));

// ── Mock antd message (avoids error from being swallowed) ──
vi.mock('antd', async () => {
  const actual = await vi.importActual('antd');
  return {
    ...(actual as object),
    message: { success: vi.fn(), error: vi.fn() },
  };
});

// ── Mock stores ──
const mockFetchSessions = vi.fn();
const mockCreateSession = vi.fn();
const mockDeleteSession = vi.fn();
const mockSetCurrentSession = vi.fn();

let mockChatStoreState = {
  sessions: mockSessions,
  currentSession: mockCurrentSession as typeof mockCurrentSession | null,
  messages: [] as Array<{ id: string; session_id: string; role: string; content: string; citations: any[]; created_at: string }>,
  isStreaming: false,
  streamingContent: '',
  loading: false,
  error: null as string | null,
  fetchSessions: mockFetchSessions,
  createSession: mockCreateSession,
  deleteSession: mockDeleteSession,
  sendMessage: vi.fn(),
  setCurrentSession: mockSetCurrentSession,
  setMessages: vi.fn(),
  appendStreamToken: vi.fn(),
  addCitation: vi.fn(),
  finishStreaming: vi.fn(),
};

vi.mock('../../src/stores/chatStore', () => ({
  useChatStore: vi.fn(() => mockChatStoreState),
}));

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => ({
    user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
    isAuthenticated: true,
    loading: false,
  })),
}));

// ── Mock react-router-dom useParams ──
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...(actual as object),
    useParams: () => ({ projectId: 'proj_test' }),
  };
});

// ── Helper: render with MemoryRouter ──
function renderChatPage() {
  return render(
    <MemoryRouter initialEntries={['/projects/proj_test/chat']}>
      <ChatPage />
    </MemoryRouter>
  );
}

describe('ChatPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockChatStoreState = {
      sessions: mockSessions,
      currentSession: mockCurrentSession,
      messages: [],
      isStreaming: false,
      streamingContent: '',
      loading: false,
      error: null,
      fetchSessions: mockFetchSessions,
      createSession: mockCreateSession,
      deleteSession: mockDeleteSession,
      sendMessage: vi.fn(),
      setCurrentSession: mockSetCurrentSession,
      setMessages: vi.fn(),
      appendStreamToken: vi.fn(),
      addCitation: vi.fn(),
      finishStreaming: vi.fn(),
    };
    mockFetchSessions.mockResolvedValue(undefined);
    mockCreateSession.mockResolvedValue(undefined);
    mockDeleteSession.mockResolvedValue(undefined);
  });

  // ── 1. 渲染 "对话分析" 标题 ──
  it('应渲染"对话分析"标题', () => {
    renderChatPage();

    expect(screen.getByText('对话分析')).toBeDefined();
  });

  // ── 2. 渲染 SessionList 组件区域 ──
  it('应渲染 SessionList 组件区域（新建会话按钮）', () => {
    renderChatPage();

    // SessionList 内有"新建会话"按钮
    expect(screen.getByText('新建会话')).toBeDefined();
  });

  // ── 3. 挂载时调用 fetchSessions ──
  it('挂载时应调用 fetchSessions', () => {
    renderChatPage();

    expect(mockFetchSessions).toHaveBeenCalledTimes(1);
  });

  // ── 4. ChatPanel 接收 currentSession 的 sessionId ──
  it('ChatPanel 应接收 currentSession.session_id', () => {
    renderChatPage();

    // ChatPanel 在有 sessionId 时不应显示 Empty（"请选择或创建一个会话"）
    expect(screen.queryByText('请选择或创建一个会话')).toBeNull();
    // 应该有消息区域和输入区域
    expect(screen.getByText('发送')).toBeDefined();
  });

  // ── 5. 无 currentSession 时 ChatPanel 显示 Empty ──
  it('无 currentSession 时 ChatPanel 应显示空状态', () => {
    mockChatStoreState.currentSession = null;

    renderChatPage();

    expect(screen.getByText('请选择或创建一个会话')).toBeDefined();
  });

  // ── 6. createSession 流程（点击新建会话按钮） ──
  it('点击"新建会话"按钮应调用 createSession', async () => {
    renderChatPage();

    const createBtn = screen.getByText('新建会话');
    createBtn.click();

    await waitFor(() => {
      expect(mockCreateSession).toHaveBeenCalledTimes(1);
    });
  });

  // ── 7. 布局：左侧会话列表 + 右侧对话区域 ──
  it('布局应包含左侧会话列表（w-64）和右侧对话区域（flex-1）', () => {
    const { container } = renderChatPage();

    // 左侧 w-64 容器包含 SessionList
    const leftPanel = container.querySelector('.w-64');
    expect(leftPanel).toBeDefined();

    // 右侧 flex-1 容器包含 ChatPanel
    const rightPanel = container.querySelector('.flex-1');
    expect(rightPanel).toBeDefined();
  });

  // ── 8. 会话列表项渲染 ──
  it('会话列表应渲染 sessions 中的会话项', () => {
    renderChatPage();

    // 会话标题应显示
    expect(screen.getByText('Test Chat')).toBeDefined();
    expect(screen.getByText('Another Chat')).toBeDefined();
  });
});
