// ============================================================
// 路由守卫
// 未登录用户自动跳转 /login，已登录渲染子路由
// ============================================================

import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuthStore } from '../stores/authStore';
import { useEffect, useState } from 'react';
import { Spin } from 'antd';

export default function ProtectedRoute() {
  const { isAuthenticated, initialize } = useAuthStore();
  const location = useLocation();
  const [initialized, setInitialized] = useState(false);

  // 应用启动时从 localStorage 恢复 Token
  useEffect(() => {
    initialize();
    // 短暂延迟确保状态更新完成
    const timer = setTimeout(() => setInitialized(true), 50);
    return () => clearTimeout(timer);
  }, [initialize]);

  // 初始化期间显示加载状态
  if (!initialized) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh' }}>
        <Spin size="large" tip="加载中..." />
      </div>
    );
  }

  // 未登录，跳转登录页
  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  // 已登录，渲染子路由
  return <Outlet />;
}
