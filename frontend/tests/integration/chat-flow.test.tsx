// ============================================================
// 对话流集成测试: 创建会话 -> 发送消息 -> 流式响应
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import ChatPanel from '../../src/components/chat/ChatPanel';

// Mock chatApi (ChatPanel directly imports chatApi for getMessages)
vi.mock('../../src/services/chatApi', () => ({
  chatApi: {
    getMessages: vi.fn().mockResolvedValue({ messages: [], session_id: 'sess_1' }),
    getSessions: vi.fn(),
    createSession: vi.fn(),
    deleteSession: vi.fn(),
    sendMessageSSE: vi.fn(),
    sendMessage: vi.fn(),
  },
}));

const mockMessages = [
  {
    id: 'msg_1',
    session_id: 'sess_1',
    role: 'user' as const,
    content: '瑞丰银行2024年营收是多少？',
    citations: [],
    created_at: '2026-07-30T10:01:00',
  },
  {
    id: 'msg_2',
    session_id: 'sess_1',
    role: 'assistant' as const,
    content: '根据2024年年报，瑞丰银行营业收入为...',
    citations: [],
    created_at: '2026-07-30T10:01:05',
  },
];

const mockSendMessage = vi.fn();
const mockSetMessages = vi.fn();

const mockChatStore = {
  sessions: [] as any[],
  currentSession: { session_id: 'sess_1', title: '测试会话', created_at: '2026-07-30T10:00:00', message_count: 2 },
  messages: mockMessages,
  loading: false,
  streamingContent: '',
  isStreaming: false,
  error: null as string | null,
  citations: new Map(),

  fetchSessions: vi.fn(),
  createSession: vi.fn(),
  deleteSession: vi.fn(),
  setCurrentSession: vi.fn(),
  fetchMessages: vi.fn(),
  sendMessage: mockSendMessage,
  cancelStream: vi.fn(),
  clearStreamingContent: vi.fn(),
  appendMessage: vi.fn(),
  setMessages: mockSetMessages,
  appendStreamToken: vi.fn(),
  addCitation: vi.fn(),
  finishStreaming: vi.fn(),
};

vi.mock('../../src/stores/chatStore', () => ({
  useChatStore: vi.fn(() => mockChatStore),
}));

// Mock sub-components
vi.mock('../../src/components/chat/MessageBubble', () => ({
  default: vi.fn(({ message }: any) => (
    <div data-testid={`message-bubble-${message.role}`}>
      <span>{message.content}</span>
    </div>
  )),
}));

vi.mock('../../src/components/chat/StreamingAnswer', () => ({
  default: vi.fn(({ content }: any) => (
    <div data-testid="streaming-answer">{content}</div>
  )),
}));

vi.mock('../../src/components/chat/QuestionInput', () => ({
  default: vi.fn(({ onSend, disabled }: any) => (
    <div data-testid="question-input">
      <button
        data-testid="send-btn"
        disabled={disabled}
        onClick={() => onSend?.('瑞丰银行2023年对比如何？')}
      >
        发送
      </button>
    </div>
  )),
}));

describe('对话流集成测试', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockChatStore.loading = false;
    mockChatStore.isStreaming = false;
    mockChatStore.streamingContent = '';
    mockChatStore.error = null;
    mockChatStore.currentSession = { session_id: 'sess_1', title: '测试会话', created_at: '2026-07-30T10:00:00', message_count: 2 };
    mockChatStore.messages = [...mockMessages];
    mockSendMessage.mockReset();
    mockSetMessages.mockReset();
  });

  it('应渲染聊天面板（消息气泡 + 输入框）', async () => {
    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    // 消息气泡应渲染
    await waitFor(() => {
      expect(screen.getByTestId('message-bubble-user')).toBeDefined();
      expect(screen.getByTestId('message-bubble-assistant')).toBeDefined();
      expect(screen.getByTestId('question-input')).toBeDefined();
    });
  });

  it('历史消息应渲染正确内容', async () => {
    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    await waitFor(() => {
      expect(screen.getByText('瑞丰银行2024年营收是多少？')).toBeDefined();
      expect(screen.getByText('根据2024年年报，瑞丰银行营业收入为...')).toBeDefined();
    });
  });

  it('流式响应中应显示 StreamingAnswer 组件', () => {
    mockChatStore.isStreaming = true;
    mockChatStore.streamingContent = '正在流式生成回答中...';

    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    expect(screen.getByTestId('streaming-answer')).toBeDefined();
    expect(screen.getByText('正在流式生成回答中...')).toBeDefined();
  });

  it('无 sessionId 时应显示空状态提示', () => {
    render(<ChatPanel sessionId="" projectId="proj_test" />);

    expect(screen.getByText('请选择或创建一个会话')).toBeDefined();
  });

  it('点击发送按钮应调用 sendMessage', async () => {
    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    const sendBtn = screen.getByTestId('send-btn');
    fireEvent.click(sendBtn);

    await waitFor(() => {
      expect(mockSendMessage).toHaveBeenCalledWith(
        'sess_1',
        '瑞丰银行2023年对比如何？',
        'proj_test'
      );
    });
  });

  it('发送按钮在流式响应中应禁用', () => {
    mockChatStore.isStreaming = true;

    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    const sendBtn = screen.getByTestId('send-btn');
    expect(sendBtn.hasAttribute('disabled')).toBe(true);
  });
});
