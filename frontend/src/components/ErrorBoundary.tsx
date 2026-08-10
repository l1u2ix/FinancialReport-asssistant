// ============================================================
// React 错误边界
// 捕获子组件渲染错误，显示友好错误页面和刷新按钮
// ============================================================

import { Component, ErrorInfo, ReactNode } from 'react';
import { Result, Button } from 'antd';

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('ErrorBoundary caught an error:', error, errorInfo);
  }

  handleRefresh = () => {
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      return this.props.fallback || (
        <Result
          status="error"
          title="页面加载失败"
          subTitle={this.state.error?.message || '未知错误'}
          extra={[
            <Button type="primary" key="refresh" onClick={this.handleRefresh}>
              刷新页面
            </Button>,
            <Button key="home" onClick={() => { window.location.href = '/dashboard'; }}>
              返回工作台
            </Button>,
          ]}
        />
      );
    }

    return this.props.children;
  }
}
