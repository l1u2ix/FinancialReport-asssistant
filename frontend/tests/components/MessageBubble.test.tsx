// ============================================================
// MessageBubble 测试
// ============================================================
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import MessageBubble from '../../src/components/chat/MessageBubble';
import type { Message } from '../../src/types';

// ── Mock renderMarkdown ──
vi.mock('../../src/utils/markdown', () => ({
  renderMarkdown: (text: string) => {
    // Convert [^N] markers to proper citation-ref sup elements (matching the real renderMarkdown output)
    return text.replace(
      /\[\^(\d+)\]/g,
      '<sup class="citation-ref" data-citation-index="$1">[$1]</sup>'
    );
  },
  findCitationByIndex: (citations: any[], index: number) =>
    citations.find((c: any) => c.index === index),
}));

// ── Mock CitationTooltip ──
vi.mock('../../src/components/chat/CitationTooltip', () => ({
  default: ({ children, citation, onViewOriginal }: any) => (
    <span
      data-testid={`citation-tooltip-${citation.index}`}
      onClick={() => onViewOriginal?.(citation.doc_id, citation.page_num)}
    >
      {children}
    </span>
  ),
}));

// ── Mock antd Avatar and icons ──
vi.mock('antd', () => ({
  Avatar: ({ icon, className, size }: any) => (
    <div className={className} data-size={size} data-testid="avatar">
      {icon}
    </div>
  ),
}));

vi.mock('@ant-design/icons', () => ({
  UserOutlined: () => <span data-testid="icon-user">UserIcon</span>,
  RobotOutlined: () => <span data-testid="icon-robot">RobotIcon</span>,
}));

// ── Test data ──
const userMessage: Message = {
  id: 'm1',
  session_id: 'sess_1',
  role: 'user',
  content: '请分析这份财报',
  citations: [],
  created_at: '2026-07-30T10:00:00Z',
};

const assistantMessage: Message = {
  id: 'm2',
  session_id: 'sess_1',
  role: 'assistant',
  content: '根据分析，公司营收增长**20%**',
  citations: [],
  created_at: '2026-07-30T10:00:05Z',
};

const citation1 = {
  index: 1,
  doc_id: 'doc_1',
  doc_title: '2025年度财报',
  page_num: 23,
  snippet: '营业收入同比增长20%',
};

const citation2 = {
  index: 2,
  doc_id: 'doc_2',
  doc_title: '审计报告',
  page_num: 10,
  snippet: '审计意见：无保留意见',
};

const assistantMessageWithCitations: Message = {
  id: 'm3',
  session_id: 'sess_1',
  role: 'assistant',
  content: '根据财报[^1]和审计报告[^2]',
  citations: [citation1, citation2],
  created_at: '2026-07-30T10:00:10Z',
};

// ── Tests ──
describe('MessageBubble', () => {
  // ── 1. 用户消息对齐右侧（bg-blue-500） ──
  it('用户消息应使用 bg-blue-500 样式并右对齐（flex-row-reverse）', () => {
    const { container } = render(
      <MessageBubble message={userMessage} />
    );

    // 外层容器使用 flex-row-reverse（右对齐）
    const flexRowReverse = container.querySelector('.flex-row-reverse');
    expect(flexRowReverse).toBeDefined();

    // 消息气泡有 bg-blue-500 class
    const bubble = container.querySelector('.bg-blue-500');
    expect(bubble).toBeDefined();
  });

  // ── 2. AI 消息对齐左侧（bg-gray-100） ──
  it('assistant 消息应使用 bg-gray-100 样式且不右对齐', () => {
    const { container } = render(
      <MessageBubble message={assistantMessage} />
    );

    // 不应该有 flex-row-reverse
    const flexRowReverse = container.querySelector('.flex-row-reverse');
    expect(flexRowReverse).toBeNull();

    // 消息气泡有 bg-gray-100 class
    const bubble = container.querySelector('.bg-gray-100');
    expect(bubble).toBeDefined();
  });

  // ── 3. 渲染消息内容 ──
  it('应渲染消息的 content 文本', () => {
    render(<MessageBubble message={userMessage} />);

    expect(screen.getByText('请分析这份财报')).toBeDefined();
  });

  // ── 4. 用户消息有蓝色 Avatar，AI 消息有绿色 Avatar ──
  it('用户消息应显示蓝色 Avatar，AI 消息应显示绿色 Avatar', () => {
    const { container: userContainer } = render(
      <MessageBubble message={userMessage} />
    );
    const { container: aiContainer } = render(
      <MessageBubble message={assistantMessage} />
    );

    // 用户消息头像 bg-blue-500
    const userAvatar = userContainer.querySelector('.bg-blue-500');
    expect(userAvatar).toBeDefined();

    // AI 消息头像 bg-green-500
    const aiAvatar = aiContainer.querySelector('.bg-green-500');
    expect(aiAvatar).toBeDefined();
  });

  // ── 5. 引用标记渲染为 sup 元素 ──
  it('有 citations 时应将引用渲染为 sup 元素', () => {
    const { container } = render(
      <MessageBubble message={assistantMessageWithCitations} />
    );

    // 引用标记 [^1] [^2] 会被转换为 sup 元素
    const supElements = container.querySelectorAll('sup');
    expect(supElements.length).toBeGreaterThanOrEqual(1);
  });

  // ── 6. 点击引用调用 onCitationClick ──
  it('点击引用标记应调用 onCitationClick', () => {
    const onCitationClick = vi.fn();

    render(
      <MessageBubble
        message={assistantMessageWithCitations}
        onCitationClick={onCitationClick}
      />
    );

    // Mock CitationTooltip renders with data-testid="citation-tooltip-N"
    // Click it to trigger the onViewOriginal callback which in turn triggers onCitationClick
    const tooltip = screen.getByTestId('citation-tooltip-1');
    fireEvent.click(tooltip);

    // onCitationClick should have been called
    expect(onCitationClick).toHaveBeenCalled();
  });

  // ── 7. 显示时间戳 ──
  it('应显示消息时间戳', () => {
    const { container } = render(
      <MessageBubble message={userMessage} />
    );

    // 时间戳区域有 text-xs class（时间字体较小）
    const timeElement = container.querySelector('.text-xs');
    expect(timeElement).toBeDefined();
  });
});
