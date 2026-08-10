// ============================================================
// 路由配置（React Router v6 + lazy 代码分割 + Suspense）
// ============================================================

import { createBrowserRouter, Navigate } from 'react-router-dom';
import { lazy, Suspense } from 'react';
import { Spin } from 'antd';
import MainLayout from '../layouts/MainLayout';
import AuthLayout from '../layouts/AuthLayout';
import ProtectedRoute from '../components/ProtectedRoute';
import LoginPage from '../pages/LoginPage';
import ForbiddenPage from '../pages/ForbiddenPage';

// 路由级代码分割
const DashboardPage = lazy(() => import('../pages/DashboardPage'));
const DocumentsPage = lazy(() => import('../pages/DocumentsPage'));
const ChatPage = lazy(() => import('../pages/ChatPage'));
const ComparisonPage = lazy(() => import('../pages/ComparisonPage'));
const ProjectSettingsPage = lazy(() => import('../pages/ProjectSettingsPage'));

// 全局加载组件
const PageLoading = () => (
  <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '100vh' }}>
    <Spin size="large" />
  </div>
);

export const router = createBrowserRouter([
  {
    path: '/login',
    element: <AuthLayout><LoginPage /></AuthLayout>,
  },
  {
    path: '/403',
    element: <ForbiddenPage />,
  },
  {
    path: '/',
    element: <ProtectedRoute />,
    children: [
      {
        element: <MainLayout />,
        children: [
          { index: true, element: <Navigate to="/dashboard" replace /> },
          {
            path: 'dashboard',
            element: (
              <Suspense fallback={<PageLoading />}>
                <DashboardPage />
              </Suspense>
            ),
          },
          {
            path: 'projects/:projectId/dashboard',
            element: (
              <Suspense fallback={<PageLoading />}>
                <DashboardPage />
              </Suspense>
            ),
          },
          {
            path: 'projects/:projectId/documents',
            element: (
              <Suspense fallback={<PageLoading />}>
                <DocumentsPage />
              </Suspense>
            ),
          },
          {
            path: 'projects/:projectId/chat',
            element: (
              <Suspense fallback={<PageLoading />}>
                <ChatPage />
              </Suspense>
            ),
          },
          {
            path: 'projects/:projectId/compare',
            element: (
              <Suspense fallback={<PageLoading />}>
                <ComparisonPage />
              </Suspense>
            ),
          },
          {
            path: 'projects/:projectId/settings',
            element: (
              <Suspense fallback={<PageLoading />}>
                <ProjectSettingsPage />
              </Suspense>
            ),
          },
        ],
      },
    ],
  },
]);
