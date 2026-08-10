// ============================================================
// 主布局（侧边栏 + 顶栏 + 内容区）
// ============================================================

import { useMemo } from 'react';
import { Layout, Menu, Button, Dropdown, Avatar, Typography } from 'antd';
import {
  DashboardOutlined,
  FileTextOutlined,
  MessageOutlined,
  SwapOutlined,
  SettingOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  LogoutOutlined,
  UserOutlined,
  FundOutlined,
} from '@ant-design/icons';
import { Outlet, useNavigate, useLocation, useParams } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import { useUIStore } from '../stores/uiStore';

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

export default function MainLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { projectId } = useParams<{ projectId: string }>();
  const { user, logout } = useAuthStore();
  const { sidebarCollapsed, toggleSidebar } = useUIStore();

  // 根据当前路由确定选中的菜单项
  const selectedKey = useMemo(() => {
    const path = location.pathname;
    if (path.endsWith('/dashboard') || path === '/dashboard') return 'dashboard';
    if (path.includes('/documents')) return 'documents';
    if (path.includes('/chat')) return 'chat';
    if (path.includes('/compare')) return 'comparison';
    if (path.includes('/settings')) return 'settings';
    return 'dashboard';
  }, [location.pathname]);

  // 导航菜单项（根据是否有 projectId 调整路径）
  const menuItems = useMemo(() => {
    const basePath = projectId ? `/projects/${projectId}` : '';
    return [
      {
        key: 'dashboard',
        icon: <DashboardOutlined />,
        label: '工作台',
        onClick: () => navigate(projectId ? `${basePath}/dashboard` : '/dashboard'),
      },
      ...(projectId ? [
        {
          key: 'documents',
          icon: <FileTextOutlined />,
          label: '文档管理',
          onClick: () => navigate(`${basePath}/documents`),
        },
        {
          key: 'chat',
          icon: <MessageOutlined />,
          label: '对话分析',
          onClick: () => navigate(`${basePath}/chat`),
        },
        {
          key: 'comparison',
          icon: <SwapOutlined />,
          label: '财报对比',
          onClick: () => navigate(`${basePath}/compare`),
        },
        {
          key: 'settings',
          icon: <SettingOutlined />,
          label: '项目设置',
          onClick: () => navigate(`${basePath}/settings`),
        },
      ] : []),
    ];
  }, [navigate, projectId]);

  // 用户下拉菜单
  const userMenuItems = [
    {
      key: 'logout',
      icon: <LogoutOutlined />,
      label: '退出登录',
      onClick: () => logout(),
    },
  ];

  return (
    <Layout className="min-h-screen">
      {/* 侧边栏 */}
      <Sider
        trigger={null}
        collapsible
        collapsed={sidebarCollapsed}
        className="border-r border-gray-200"
        style={{ background: '#fff' }}
        width={220}
      >
        {/* Logo */}
        <div className="flex items-center justify-center h-16 border-b border-gray-100">
          <FundOutlined className="text-2xl text-blue-600 mr-2" />
          {!sidebarCollapsed && <Text strong className="text-gray-800">财报分析中台</Text>}
        </div>

        {/* 菜单 */}
        <Menu
          mode="inline"
          selectedKeys={[selectedKey]}
          items={menuItems}
          className="border-r-0 mt-2"
        />
      </Sider>

      {/* 主体 */}
      <Layout>
        {/* 顶栏 */}
        <Header className="bg-white px-4 flex items-center justify-between border-b border-gray-200 h-14 leading-[56px]">
          <Button
            type="text"
            icon={sidebarCollapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={toggleSidebar}
          />

          <Dropdown menu={{ items: userMenuItems }} placement="bottomRight">
            <div className="flex items-center gap-2 cursor-pointer">
              <Avatar size="small" icon={<UserOutlined />} />
              <Text className="hidden sm:inline">{user?.username || '用户'}</Text>
            </div>
          </Dropdown>
        </Header>

        {/* 内容区 */}
        <Content className="m-4 p-6 bg-white rounded-lg min-h-[calc(100vh-96px)] overflow-auto">
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
