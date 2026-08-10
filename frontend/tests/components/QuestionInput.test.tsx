// ============================================================
// QuestionInput 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import QuestionInput from '../../src/components/chat/QuestionInput';

// ── Mock antd ──
vi.mock('antd', () => {
  const ActualReact = require('react');
  return {
    Input: {
      TextArea: (props: any) =>
        ActualReact.createElement('textarea', {
          value: props.value || '',
          placeholder: props.placeholder,
          disabled: props.disabled,
          maxLength: props.maxLength,
          'data-testid': 'question-textarea',
          onChange: (e: any) => props.onChange?.(e),
          onKeyDown: (e: any) => props.onKeyDown?.(e),
        }),
    },
    Button: ({ children, onClick, disabled, icon, type, size }: any) => (
      <button
        data-testid="send-button"
        disabled={disabled}
        data-type={type}
        data-size={size}
        onClick={onClick}
      >
        {icon}
        {children}
      </button>
    ),
    Space: ({ children, direction, size, className }: any) => (
      <div className={className} data-direction={direction} data-size={size}>
        {children}
      </div>
    ),
  };
});

vi.mock('@ant-design/icons', () => ({
  SendOutlined: () => <span data-testid="icon-send">SendIcon</span>,
}));

// ── Tests ──
describe('QuestionInput', () => {
  let onSend: ReturnType<typeof vi.fn>;

  function renderInput(props: Partial<{
    onSend: (content: string) => void;
    disabled: boolean;
    maxLength: number;
    placeholder: string;
  }> = {}) {
    onSend = vi.fn();
    return render(
      <QuestionInput
        onSend={props.onSend ?? onSend}
        disabled={props.disabled ?? false}
        maxLength={props.maxLength ?? 2000}
        placeholder={props.placeholder ?? '输入问题...'}
      />
    );
  }

  beforeEach(() => {
    vi.clearAllMocks();
  });

  // ── 1. 渲染 textarea 并显示 placeholder ──
  it('应渲染 textarea 并显示 placeholder', () => {
    renderInput({ placeholder: '请输入您的问题...' });

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;
    expect(textarea).toBeDefined();
    expect(textarea.placeholder).toBe('请输入您的问题...');
  });

  // ── 2. Enter 键发送消息 ──
  it('按 Enter 键应发送消息并清空输入', () => {
    renderInput();

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;

    // 输入内容
    fireEvent.change(textarea, { target: { value: '测试问题' } });

    // 按 Enter
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    expect(onSend).toHaveBeenCalledTimes(1);
    expect(onSend).toHaveBeenCalledWith('测试问题');
  });

  // ── 3. Shift+Enter 插入换行（不发送） ──
  it('按 Shift+Enter 不应触发发送', () => {
    renderInput();

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;

    // 输入内容
    fireEvent.change(textarea, { target: { value: '第一行' } });

    // 按 Shift+Enter
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });

    // onSend 不应被调用
    expect(onSend).not.toHaveBeenCalled();
  });

  // ── 4. 空白输入不调用 onSend ──
  it('输入仅包含空格时不应调用 onSend', () => {
    renderInput();

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;

    // 输入空白
    fireEvent.change(textarea, { target: { value: '   ' } });

    // 按 Enter
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    expect(onSend).not.toHaveBeenCalled();
  });

  // ── 5. 空输入不调用 onSend ──
  it('输入为空时按 Enter 不应调用 onSend', () => {
    renderInput();

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;

    // 按 Enter 但无内容
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    expect(onSend).not.toHaveBeenCalled();
  });

  // ── 6. disabled 状态禁止发送 ──
  it('disabled 为 true 时按钮应禁用且不响应 Enter 键发送', () => {
    renderInput({ disabled: true });

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;
    const button = screen.getByTestId('send-button') as HTMLButtonElement;

    // textarea 禁用
    expect(textarea.disabled).toBe(true);

    // 按钮禁用
    expect(button.disabled).toBe(true);

    // 尝试输入并按 Enter
    fireEvent.change(textarea, { target: { value: 'test' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    expect(onSend).not.toHaveBeenCalled();
  });

  // ── 7. 字符计数字显示 ──
  it('应显示剩余字符计数', () => {
    renderInput({ maxLength: 2000 });

    // 初始状态 2000 字剩余
    expect(screen.getByText(/2000 字/)).toBeDefined();
  });

  // ── 8. 输入后字符计数字更新 ──
  it('输入文本后剩余字符数应更新', () => {
    renderInput({ maxLength: 100 });

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;

    // 输入 10 个字符
    fireEvent.change(textarea, { target: { value: '1234567890' } });

    // 剩余 90 字
    expect(screen.getByText(/90 字/)).toBeDefined();
  });

  // ── 9. 剩余字符数少时变红 ──
  it('剩余字符数 < 50 时应显示红色（text-red-500）', () => {
    renderInput({ maxLength: 100 });

    const textarea = screen.getByTestId('question-textarea') as HTMLTextAreaElement;

    // 输入 55 个字符（剩余 45 < 50）
    fireEvent.change(textarea, { target: { value: 'x'.repeat(55) } });

    // 应有 text-red-500 class
    const counterText = screen.getByText(/45 字/);
    expect(counterText.className).toContain('text-red-500');
  });
});
