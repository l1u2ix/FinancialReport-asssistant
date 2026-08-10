// ============================================================
// AuthLayout 测试
// ============================================================
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import AuthLayout from '../../src/layouts/AuthLayout';

describe('AuthLayout', () => {
  it('应渲染子组件内容', () => {
    render(
      <AuthLayout>
        <div data-testid="child">Login Form</div>
      </AuthLayout>
    );
    expect(screen.getByTestId('child')).toBeDefined();
    expect(screen.getByText('Login Form')).toBeDefined();
  });

  it('应显示系统标题', () => {
    render(<AuthLayout><div /></AuthLayout>);
    expect(screen.getByText('财报分析中台')).toBeDefined();
  });

  it('应显示副标题说明', () => {
    render(<AuthLayout><div /></AuthLayout>);
    expect(screen.getByText('企业级财报/研报深度分析系统')).toBeDefined();
  });
});
