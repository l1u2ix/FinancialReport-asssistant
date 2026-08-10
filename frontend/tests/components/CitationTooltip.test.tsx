// ============================================================
// CitationTooltip 测试
// ============================================================
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import CitationTooltip from '../../src/components/chat/CitationTooltip';
import type { Citation } from '../../src/types';

// ── Mock antd Tooltip and Button ──
vi.mock('antd', () => {
  const ActualReact = require('react');
  return {
    Tooltip: ({ title, children }: any) =>
      ActualReact.createElement(
        'span',
        { 'data-testid': 'mock-tooltip' },
        children,
        ActualReact.createElement(
          'span',
          { 'data-testid': 'tooltip-content', style: { display: 'none' } },
          title
        )
      ),
    Button: ({ children, onClick, icon, type, size, className }: any) => (
      <button
        data-testid="cite-button"
        data-type={type}
        data-size={size}
        className={className}
        onClick={onClick}
      >
        {icon}
        {children}
      </button>
    ),
  };
});

vi.mock('@ant-design/icons', () => ({
  FileTextOutlined: () => <span data-testid="icon-file-text">FileIcon</span>,
}));

// ── Test data ──
const mockCitation: Citation = {
  index: 1,
  doc_id: 'doc_001',
  doc_title: '2025年度财务报告',
  page_num: 42,
  snippet: '营业收入同比增长20%，净利润增长15%',
};

const mockCitationNoSnippet: Citation = {
  index: 2,
  doc_id: 'doc_002',
  doc_title: '审计报告',
  page_num: 10,
  snippet: '',
};

// ── Tests ──
describe('CitationTooltip', () => {
  // ── 1. 渲染 children ──
  it('应渲染 children 内容', () => {
    render(
      <CitationTooltip citation={mockCitation}>
        <sup>[1]</sup>
      </CitationTooltip>
    );

    // children 中的 sup 元素应被渲染
    expect(screen.getByText('[1]')).toBeDefined();
  });

  // ── 2. Tooltip 显示 doc_title 和 page_num ──
  it('Tooltip 内容应显示 doc_title 和 page_num', () => {
    render(
      <CitationTooltip citation={mockCitation}>
        <sup>[1]</sup>
      </CitationTooltip>
    );

    // Tooltip 内容包含文档标题和页码
    const tooltipContent = screen.getByTestId('tooltip-content');
    expect(tooltipContent.textContent).toContain('2025年度财务报告');
    expect(tooltipContent.textContent).toContain('42');
  });

  // ── 3. 提供 onViewOriginal 时渲染"查看原文"按钮 ──
  it('提供 onViewOriginal 时应渲染"查看原文"按钮', () => {
    const onViewOriginal = vi.fn();
    render(
      <CitationTooltip
        citation={mockCitation}
        onViewOriginal={onViewOriginal}
      >
        <sup>[1]</sup>
      </CitationTooltip>
    );

    // "查看原文"按钮存在
    const button = screen.getByTestId('cite-button');
    expect(button).toBeDefined();
    expect(button.textContent).toContain('查看原文');
  });

  // ── 4. snippet 在 Tooltip 中显示 ──
  it('Tooltip 内容应显示 snippet 片段', () => {
    render(
      <CitationTooltip citation={mockCitation}>
        <sup>[1]</sup>
      </CitationTooltip>
    );

    const tooltipContent = screen.getByTestId('tooltip-content');
    expect(tooltipContent.textContent).toContain('营业收入同比增长20%');
  });

  // ── 5. 无 onViewOriginal 时不渲染"查看原文"按钮 ──
  it('未提供 onViewOriginal 时不应渲染"查看原文"按钮', () => {
    render(
      <CitationTooltip citation={mockCitation}>
        <sup>[1]</sup>
      </CitationTooltip>
    );

    // 按钮不应存在
    expect(screen.queryByTestId('cite-button')).toBeNull();
  });

  // ── 6. 点击"查看原文"调用 onViewOriginal ──
  it('点击"查看原文"按钮应调用 onViewOriginal 并传入 doc_id 和 page_num', () => {
    const onViewOriginal = vi.fn();
    render(
      <CitationTooltip
        citation={mockCitation}
        onViewOriginal={onViewOriginal}
      >
        <sup>[1]</sup>
      </CitationTooltip>
    );

    const button = screen.getByTestId('cite-button');
    fireEvent.click(button);

    expect(onViewOriginal).toHaveBeenCalledTimes(1);
    expect(onViewOriginal).toHaveBeenCalledWith('doc_001', 42);
  });

  // ── 7. 无 snippet 时不显示引用文本 ──
  it('snippet 为空时应处理缺失情况', () => {
    render(
      <CitationTooltip citation={mockCitationNoSnippet}>
        <sup>[2]</sup>
      </CitationTooltip>
    );

    // Tooltip 仍应包含文档标题和页码
    const tooltipContent = screen.getByTestId('tooltip-content');
    expect(tooltipContent.textContent).toContain('审计报告');
    expect(tooltipContent.textContent).toContain('10');
  });
});
