// ============================================================
// 认证页布局（居中卡片式）
// ============================================================

import { ReactNode } from 'react';
import { Layout, Typography } from 'antd';
import { FundOutlined } from '@ant-design/icons';

const { Content } = Layout;
const { Title } = Typography;

interface AuthLayoutProps {
  children: ReactNode;
}

export default function AuthLayout({ children }: AuthLayoutProps) {
  return (
    <Layout className="min-h-screen bg-gradient-to-br from-blue-50 to-indigo-100">
      <Content className="flex items-center justify-center">
        <div className="w-full max-w-md p-8 bg-white rounded-lg shadow-lg">
          {/* Logo + 标题 */}
          <div className="text-center mb-8">
            <FundOutlined className="text-5xl text-blue-600 mb-4" />
            <Title level={3} className="text-gray-800">
              财报分析中台
            </Title>
            <p className="text-gray-500 text-sm">企业级财报/研报深度分析系统</p>
          </div>

          {/* 表单区域 */}
          {children}
        </div>
      </Content>
    </Layout>
  );
}
