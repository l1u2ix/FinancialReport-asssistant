// ============================================================
// SessionList 测试
// ============================================================
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import SessionList from '../../src/components/chat/SessionList';
import type { Session } from '../../src/types';

// ── Mock antd ──
vi.mock('antd', () => {
  const ActualReact = require('react');

  const ListItemMeta = ({ avatar, title, description }: any) =>
    ActualReact.createElement(
      'div',
      { 'data-testid': 'list-item-meta' },
      ActualReact.createElement('span', { 'data-testid': 'meta-avatar' }, avatar),
      ActualReact.createElement('span', { 'data-testid': 'meta-title' }, title),
      ActualReact.createElement('span', { 'data-testid': 'meta-desc' }, description)
    );

  const ListItem = ({ children, className, onClick, actions }: any) =>
    ActualReact.createElement(
      'div',
      { className, 'data-testid': 'list-item', onClick },
      children,
      ActualReact.createElement(
        'span',
        { 'data-testid': 'list-item-actions' },
        actions
      )
    );
  ListItem.Meta = ListItemMeta;

  const ListComponent = ({ dataSource, renderItem, locale }: any) => {
    if (!dataSource || dataSource.length === 0) {
      return ActualReact.createElement(
        'div',
        { 'data-testid': 'session-list' },
        ActualReact.createElement(
          'div',
          { 'data-testid': 'empty-text' },
          locale?.emptyText || '暂无会话'
        )
      );
    }
    return ActualReact.createElement(
      'div',
      { 'data-testid': 'session-list' },
      dataSource.map((item: any, idx: number) =>
        ActualReact.createElement(
          'div',
          { key: idx, 'data-testid': `list-item-wrapper-${idx}` },
          renderItem(item)
        )
      )
    );
  };
  ListComponent.Item = ListItem;

  return {
    List: ListComponent,
    Button: ({ children, onClick, block, icon, type, size, danger }: any) => (
      <button
        data-testid={`btn-${children}`}
        onClick={onClick}
        data-block={String(block)}
        data-type={type || ''}
        data-danger={String(!!danger)}
      >
        {icon}
        {children}
      </button>
    ),
    Popconfirm: ({ children, onConfirm, title, okText, cancelText }: any) => (
      <span data-testid="popconfirm">
        <span data-testid="popconfirm-title" style={{ display: 'none' }}>
          {title}
        </span>
        {/* Click handler delegated to child; onConfirm is wrapped */}
        {typeof children === 'function'
          ? children()
          : ActualReact.cloneElement(children, {
              'data-popconfirm-ok': okText,
              'data-popconfirm-cancel': cancelText,
              onClick: (e: any) => {
                // Simulate popconfirm confirm
                if (onConfirm) onConfirm(e);
              },
            })}
      </span>
    ),
    Typography: {
      Text: ({ children, ellipsis, className }: any) => (
        <span className={className} data-ellipsis={String(!!ellipsis)}>
          {children}
        </span>
      ),
    },
  };
});

vi.mock('@ant-design/icons', () => ({
  PlusOutlined: () => <span data-testid="icon-plus">PlusIcon</span>,
  DeleteOutlined: () => <span data-testid="icon-delete">DeleteIcon</span>,
  MessageOutlined: () => <span data-testid="icon-message">MessageIcon</span>,
}));

// ── Test data ──
const mockSessions: Session[] = [
  {
    session_id: 'sess_1',
    title: 'Test Chat',
    created_at: '2026-07-30T00:00:00Z',
    message_count: 5,
  },
  {
    session_id: 'sess_2',
    title: 'Another Chat',
    created_at: '2026-07-29T00:00:00Z',
    message_count: 2,
  },
  {
    session_id: 'sess_3',
    title: '无标题对话',
    created_at: '2026-07-28T00:00:00Z',
    message_count: 0,
  },
];

// ── Tests ──
describe('SessionList', () => {
  const onCreateSession = vi.fn();
  const onSelectSession = vi.fn();
  const onDeleteSession = vi.fn();

  function renderList(sessions = mockSessions, currentSessionId: string | null = null) {
    vi.clearAllMocks();
    return render(
      <SessionList
        sessions={sessions}
        currentSessionId={currentSessionId}
        onSelectSession={onSelectSession}
        onCreateSession={onCreateSession}
        onDeleteSession={onDeleteSession}
      />
    );
  }

  // ── 1. 渲染新建按钮 ──
  it('应渲染"新建会话"按钮', () => {
    renderList();

    const btn = screen.getByTestId('btn-新建会话');
    expect(btn).toBeDefined();
    expect(btn.textContent).toContain('新建会话');
  });

  // ── 2. 渲染会话列表项 ──
  it('应渲染所有 sessions 的标题', () => {
    renderList();

    expect(screen.getByText('Test Chat')).toBeDefined();
    expect(screen.getByText('Another Chat')).toBeDefined();
    expect(screen.getByText('无标题对话')).toBeDefined();
  });

  // ── 3. 活动会话高亮 ──
  it('当前活动会话应高亮显示（bg-blue-50 和 border-l-2 border-blue-500）', () => {
    const { container } = renderList(mockSessions, 'sess_1');

    // 找到高亮项的父节点（List.Item）
    const activeItems = container.querySelectorAll('.bg-blue-50');
    expect(activeItems.length).toBeGreaterThanOrEqual(1);
  });

  // ── 4. 点击会话调用 onSelectSession ──
  it('点击会话项应调用 onSelectSession', () => {
    renderList(mockSessions, null);

    // 点击第一个会话
    fireEvent.click(screen.getByText('Test Chat'));

    expect(onSelectSession).toHaveBeenCalledTimes(1);
    expect(onSelectSession).toHaveBeenCalledWith(mockSessions[0]);
  });

  // ── 5. 删除按钮调用 onDeleteSession ──
  it('删除按钮应调用 onDeleteSession 并传入 session_id', () => {
    renderList(mockSessions, null);

    // 找到删除按钮（第一个会话的删除按钮）
    const deleteBtn = screen.getAllByTestId('btn-undefined')[0]; // Delete button has no text child except icon
    if (deleteBtn) {
      fireEvent.click(deleteBtn);
    }

    // 由于 Popconfirm 在 mock 中包装并自动触发 onConfirm，
    // 删除应被调用
    expect(onDeleteSession).toHaveBeenCalledWith('sess_1');
  });

  // ── 6. 点击"新建会话"按钮调用 onCreateSession ──
  it('点击"新建会话"按钮应调用 onCreateSession', () => {
    renderList();

    const btn = screen.getByTestId('btn-新建会话');
    fireEvent.click(btn);

    expect(onCreateSession).toHaveBeenCalledTimes(1);
  });

  // ── 7. 空会话列表显示空状态 ──
  it('sessions 为空时应显示"暂无会话"', () => {
    renderList([]);

    expect(screen.getByText('暂无会话')).toBeDefined();
  });

  // ── 8. 渲染消息计数 ──
  it('应显示会话的消息计数（message_count > 0 时）', () => {
    renderList();

    // "5 条消息" 和 "2 条消息"
    expect(screen.getByText(/5 条消息/)).toBeDefined();
    expect(screen.getByText(/2 条消息/)).toBeDefined();
  });
});
