// ============================================================
// ErrorBoundary 测试
// ============================================================
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ErrorBoundary } from '../../src/components/ErrorBoundary';

// 用于触发错误的子组件
function BrokenComponent() {
  throw new Error('Test error occurred');
}

describe('ErrorBoundary', () => {
  it('正常渲染子组件', () => {
    render(
      <ErrorBoundary>
        <div>Normal Content</div>
      </ErrorBoundary>
    );
    expect(screen.getByText('Normal Content')).toBeDefined();
  });

  it('子组件出错时应显示错误页面', () => {
    // 抑制控制台错误输出
    vi.spyOn(console, 'error').mockImplementation(() => {});

    render(
      <ErrorBoundary>
        <BrokenComponent />
      </ErrorBoundary>
    );

    expect(screen.getByText('页面加载失败')).toBeDefined();
    expect(screen.getByText('刷新页面')).toBeDefined();
    expect(screen.getByText('返回工作台')).toBeDefined();
  });

  it('应支持自定义 fallback', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});

    render(
      <ErrorBoundary fallback={<div>Custom Error UI</div>}>
        <BrokenComponent />
      </ErrorBoundary>
    );

    expect(screen.getByText('Custom Error UI')).toBeDefined();
  });
});
