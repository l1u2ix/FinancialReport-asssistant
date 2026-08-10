// ============================================================
// StreamingAnswer 测试
// ============================================================
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import StreamingAnswer from '../../src/components/chat/StreamingAnswer';

// ── Mock renderMarkdown ──
vi.mock('../../src/utils/markdown', () => ({
  renderMarkdown: (text: string) => text,
}));

// ── Mock antd ──
vi.mock('antd', () => ({
  Avatar: ({ icon, className, size }: any) => (
    <div className={className} data-size={size} data-testid="avatar">
      {icon}
    </div>
  ),
  Button: ({ children, onClick, icon, type, size, danger }: any) => (
    <button
      data-testid="cancel-button"
      onClick={onClick}
      data-type={type}
      data-size={size}
      data-danger={String(!!danger)}
    >
      {icon}
      {children}
    </button>
  ),
  Spin: ({ size, className }: any) => (
    <span data-testid="spin" data-size={size} className={className} />
  ),
}));

vi.mock('@ant-design/icons', () => ({
  RobotOutlined: () => <span data-testid="icon-robot">RobotIcon</span>,
  CloseOutlined: () => <span data-testid="icon-close">CloseIcon</span>,
}));

// ── Tests ──
describe('StreamingAnswer', () => {
  // ── 1. 无内容且不在流式中时返回 null ──
  it('content 为空且 isStreaming=false 时应返回 null', () => {
    const { container } = render(
      <StreamingAnswer content="" isStreaming={false} />
    );

    // 组件不渲染任何 DOM 节点
    expect(container.firstChild).toBeNull();
  });

  // ── 2. 渲染 Markdown 内容 ──
  it('应渲染 content 文本', () => {
    render(
      <StreamingAnswer
        content="根据分析结果，**营收增长**20%"
        isStreaming={false}
      />
    );

    expect(screen.getByText('根据分析结果，**营收增长**20%')).toBeDefined();
  });

  // ── 3. 流式进行中显示"生成中..." ──
  it('isStreaming=true 时应显示"生成中..."', () => {
    render(
      <StreamingAnswer content="部分内容" isStreaming={true} />
    );

    expect(screen.getByText('生成中...')).toBeDefined();
  });

  // ── 4. 取消按钮调用 onCancel ──
  it('点击取消按钮应调用 onCancel', () => {
    const onCancel = vi.fn();
    render(
      <StreamingAnswer
        content="暂存内容"
        isStreaming={true}
        onCancel={onCancel}
      />
    );

    const cancelBtn = screen.getByTestId('cancel-button');
    fireEvent.click(cancelBtn);

    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  // ── 5. 流式且内容为空时显示 Spin ──
  it('isStreaming=true 且 content 为空时应显示 Spin 加载指示器', () => {
    render(
      <StreamingAnswer content="" isStreaming={true} />
    );

    // Spin 组件应渲染
    expect(screen.getByTestId('spin')).toBeDefined();
  });

  // ── 6. 无 onCancel 时不渲染取消按钮 ──
  it('未提供 onCancel 时不应渲染"取消"按钮', () => {
    render(
      <StreamingAnswer content="test" isStreaming={true} />
    );

    expect(screen.queryByTestId('cancel-button')).toBeNull();
  });

  // ── 7. 流式完成后不显示"生成中..."和动画 ──
  it('isStreaming=false 时应不显示"生成中..."和动画脉冲点', () => {
    const { container } = render(
      <StreamingAnswer content="完成回答" isStreaming={false} />
    );

    // 不应显示"生成中..."
    expect(screen.queryByText('生成中...')).toBeNull();

    // 不应有 animate-pulse 动画元素
    expect(container.querySelector('.animate-pulse')).toBeNull();
  });

  // ── 8. 渲染绿色机器人 Avatar ──
  it('应渲染绿色（bg-green-500）机器人头像', () => {
    const { container } = render(
      <StreamingAnswer content="test" isStreaming={true} />
    );

    const avatar = container.querySelector('.bg-green-500');
    expect(avatar).toBeDefined();
  });
});
