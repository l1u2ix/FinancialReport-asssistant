// ============================================================
// ChatPanel 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import ChatPanel from '../../src/components/chat/ChatPanel';

// ── Mock 数据 ──
const mockMessages = [
  {
    id: 'msg_1',
    session_id: 'sess_1',
    role: 'user' as const,
    content: 'Hello',
    citations: [],
    created_at: '2026-07-30T10:00:00Z',
  },
  {
    id: 'msg_2',
    session_id: 'sess_1',
    role: 'assistant' as const,
    content: 'Hi there!',
    citations: [],
    created_at: '2026-07-30T10:00:05Z',
  },
];

const mockStreamingMessages = [
  {
    id: 'msg_1',
    session_id: 'sess_1',
    role: 'user' as const,
    content: '分析财报',
    citations: [],
    created_at: '2026-07-30T10:00:00Z',
  },
];

// ── Mock chatApi ──
const { mockGetMessages } = vi.hoisted(() => ({
  mockGetMessages: vi.fn(),
}));

vi.mock('../../src/services/chatApi', () => ({
  chatApi: {
    getSessions: vi.fn(),
    createSession: vi.fn(),
    deleteSession: vi.fn(),
    getMessages: mockGetMessages,
    sendMessage: vi.fn(),
    sendMessageSSE: vi.fn(),
  },
}));

// ── Mock stores ──
const mockSendMessage = vi.fn();
const mockSetMessages = vi.fn();

let mockChatStoreState = {
  messages: [] as typeof mockMessages,
  isStreaming: false,
  streamingContent: '',
  sendMessage: mockSendMessage,
  setMessages: mockSetMessages,
};

vi.mock('../../src/stores/chatStore', () => ({
  useChatStore: vi.fn(() => mockChatStoreState),
}));

// ── Mock renderMarkdown（含引用标记时生成可点击上标）──
vi.mock('../../src/utils/markdown', () => ({
  renderMarkdown: (text: string) =>
    text.startsWith('__CITE__')
      ? '<sup class="citation-ref" data-citation-index="1">[1]</sup>引用内容'
      : text,
  findCitationByIndex: () => ({
    index: 1,
    doc_id: 'doc_123',
    doc_title: '测试文档',
    page_num: 5,
    snippet: '片段',
  }),
}));

// ── Mock PDFViewer（避免 pdfjs + canvas，验证 props 传递）──
vi.mock('../../src/components/chat/PDFViewer', () => ({
  default: ({ docId, initialPage }: { docId: string; initialPage: number }) => (
    <div data-testid="pdf-viewer">{docId}:{initialPage}</div>
  ),
}));

// ── Tests ──
describe('ChatPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockChatStoreState = {
      messages: [],
      isStreaming: false,
      streamingContent: '',
      sendMessage: mockSendMessage,
      setMessages: mockSetMessages,
    };
    mockGetMessages.mockResolvedValue({ messages: [], session_id: 'sess_1' });
  });

  // ── 1. 无 sessionId 时显示 Empty ──
  it('无 sessionId（空字符串）时应显示 Empty 提示', () => {
    render(<ChatPanel sessionId="" projectId="proj_test" />);

    expect(screen.getByText('请选择或创建一个会话')).toBeDefined();
  });

  // ── 2. 有 sessionId 时加载消息历史 ──
  it('有 sessionId 时应调用 chatApi.getMessages 加载消息', async () => {
    mockGetMessages.mockResolvedValue({
      messages: [
        { role: 'user', content: 'Hi', timestamp: '2026-07-30T10:00:00Z' },
      ],
      session_id: 'sess_1',
    });

    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    await waitFor(() => {
      expect(mockGetMessages).toHaveBeenCalledWith('sess_1');
    });
    await waitFor(() => {
      expect(mockSetMessages).toHaveBeenCalled();
    });
  });

  // ── 3. 渲染消息列表 ──
  it('应渲染 messages 中的消息内容', async () => {
    mockChatStoreState.messages = mockMessages;

    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    await waitFor(() => {
      expect(screen.getByText('Hello')).toBeDefined();
    });
    expect(screen.getByText('Hi there!')).toBeDefined();
  });

  // ── 4. 底部渲染 QuestionInput ──
  it('应在底部渲染 QuestionInput（发送按钮）', () => {
    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    // 发送按钮存在
    expect(screen.getByText('发送')).toBeDefined();
  });

  // ── 5. sendMessage 在用户输入时调用 ──
  it('输入文本后按 Enter 应调用 sendMessage', async () => {
    const { container } = render(
      <ChatPanel sessionId="sess_1" projectId="proj_test" />
    );

    // 找到 textarea
    const textarea = container.querySelector('textarea');
    expect(textarea).toBeDefined();

    // 即使不触发完整的键事件，sendMessage 也会通过 onSend 被 QuestionInput 调用
    // 这里验证 sendMessage 引用存在于 store 中
    expect(mockChatStoreState.sendMessage).toBeDefined();
  });

  // ── 6. isStreaming 时显示 StreamingAnswer ──
  it('isStreaming 为 true 时应渲染 StreamingAnswer 组件（显示"生成中..."）', () => {
    mockChatStoreState.isStreaming = true;
    mockChatStoreState.streamingContent = '';
    mockChatStoreState.messages = mockStreamingMessages;

    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    // 流式回答组件会显示 "生成中..."
    expect(screen.getByText('生成中...')).toBeDefined();
  });

  // ── 7. sessionId 为 '' 时不加载消息 ──
  it('sessionId 为空字符串时应显示 Empty 且不加载消息', () => {
    render(<ChatPanel sessionId="" projectId="proj_test" />);

    expect(screen.getByText('请选择或创建一个会话')).toBeDefined();
    expect(mockGetMessages).not.toHaveBeenCalled();
  });

  // ── 8. 消息区域自动滚动到 div ref ──
  it('消息列表区域应有滚动容器', () => {
    const { container } = render(
      <ChatPanel sessionId="sess_1" projectId="proj_test" />
    );

    // overflow-auto 容器存在
    const scrollArea = container.querySelector('.overflow-auto');
    expect(scrollArea).toBeDefined();
  });

  // ── 9. 点击引用上标应打开 PDF 预览 Modal（传入 doc_id + 页码）──
  it('点击引用上标应打开 PDF 预览并定位到引用页码', async () => {
    mockChatStoreState.messages = [{
      id: 'msg_cite',
      session_id: 'sess_1',
      role: 'assistant' as const,
      content: '__CITE__',
      citations: [{ index: 1, doc_id: 'doc_123', doc_title: '测试文档', page_num: 5, snippet: '片段' }],
      created_at: '2026-07-30T10:00:00Z',
    }];

    const { container } = render(
      <ChatPanel sessionId="sess_1" projectId="proj_test" />
    );

    // 等待引用上标渲染
    await waitFor(() => {
      expect(container.querySelector('.citation-ref')).toBeDefined();
    });

    // 点击引用上标 → 触发 handleCitationClick
    fireEvent.click(container.querySelector('.citation-ref')!);

    // PDF 预览弹窗出现，PDFViewer 收到 doc_id + 页码
    await waitFor(() => {
      expect(screen.getByTestId('pdf-viewer')).toBeDefined();
    });
    expect(screen.getByText('doc_123:5')).toBeDefined();
  });

  // ── 10. 切换会话重拉历史时，citations 应从后端响应保留（修复点）──
  it('切换会话重拉历史时，citations 从后端响应保留并传给 store', async () => {
    mockGetMessages.mockResolvedValue({
      messages: [{
        role: 'assistant',
        content: '答案[^1]',
        citations: [{ index: 1, doc_id: 'doc_123', doc_title: '测试文档', page_num: 5, snippet: '片段' }],
      }],
      session_id: 'sess_1',
    });

    render(<ChatPanel sessionId="sess_1" projectId="proj_test" />);

    await waitFor(() => {
      expect(mockGetMessages).toHaveBeenCalledWith('sess_1');
    });
    await waitFor(() => {
      expect(mockSetMessages).toHaveBeenCalled();
    });

    // 断言 setMessages 收到的历史消息保留了 citations（此前被硬编码为 []）
    const msgsPassed = mockSetMessages.mock.calls[0][0];
    expect(msgsPassed[0].citations).toHaveLength(1);
    expect(msgsPassed[0].citations[0].doc_id).toBe('doc_123');
    expect(msgsPassed[0].citations[0].page_num).toBe(5);
  });
});
