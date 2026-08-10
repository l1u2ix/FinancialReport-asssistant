// ============================================================
// 工作台页面（全局工作台 + 项目工作台）
// ============================================================

import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Typography, Space, Modal, Input, Button } from 'antd';
import { CommentOutlined, FileTextOutlined, SwapOutlined, SettingOutlined } from '@ant-design/icons';
import { useDashboardStore } from '../stores/dashboardStore';
import { useProjectStore } from '../stores/projectStore';
import ResourceMonitor from '../components/dashboard/ResourceMonitor';
import ProjectList from '../components/dashboard/ProjectList';
import QuickUpload from '../components/dashboard/QuickUpload';
import RecentDocuments from '../components/dashboard/RecentDocuments';

const { Title } = Typography;

export default function DashboardPage() {
  const navigate = useNavigate();
  const { projectId } = useParams<{ projectId: string }>();
  const { healthStatus, recentDocuments, fetchHealth, fetchRecentDocuments, loading } =
    useDashboardStore();
  const { projects, fetchProjects, createProject } = useProjectStore();

  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');

  useEffect(() => {
    fetchHealth();
    fetchProjects();

    if (projectId) {
      fetchRecentDocuments(projectId);
    }

    // 每 30 秒自动刷新资源监控
    const interval = setInterval(() => {
      fetchHealth();
    }, 30000);

    return () => clearInterval(interval);
  }, [projectId, fetchHealth, fetchProjects, fetchRecentDocuments]);

  const handleCreateProject = async () => {
    if (!newProjectName.trim()) return;
    await createProject({ name: newProjectName.trim() });
    setCreateModalOpen(false);
    setNewProjectName('');
  };

  // 项目工作台
  if (projectId) {
    return (
      <div>
        <Title level={4} className="mb-4">
          项目：{projects.find(p => p.project_id === projectId)?.name || projectId}
        </Title>

        {/* 快速上传 */}
        <QuickUpload
          projectId={projectId}
          onUploadSuccess={() => fetchRecentDocuments(projectId)}
        />

        {/* 最近文档 */}
        <RecentDocuments
          documents={recentDocuments}
          onViewAll={() => navigate(`/projects/${projectId}/documents`)}
          onDocumentClick={() => {}}
        />

        {/* 快速入口 */}
        <div className="flex gap-3 mt-4">
          <Button
            icon={<CommentOutlined />}
            onClick={() => navigate(`/projects/${projectId}/chat`)}
          >
            开始对话
          </Button>
          <Button
            icon={<FileTextOutlined />}
            onClick={() => navigate(`/projects/${projectId}/documents`)}
          >
            文档管理
          </Button>
          <Button
            icon={<SwapOutlined />}
            onClick={() => navigate(`/projects/${projectId}/compare`)}
          >
            财报对比
          </Button>
          <Button
            icon={<SettingOutlined />}
            onClick={() => navigate(`/projects/${projectId}/settings`)}
          >
            项目设置
          </Button>
        </div>
      </div>
    );
  }

  // 全局工作台
  return (
    <div>
      <Title level={4} className="mb-4">工作台</Title>

      {/* 系统资源监控 */}
      <ResourceMonitor
        healthStatus={healthStatus}
        loading={loading}
        onRefresh={fetchHealth}
      />

      {/* 项目列表 */}
      <ProjectList
        projects={projects}
        onCreateProject={() => setCreateModalOpen(true)}
        onEnterProject={(pid) => navigate(`/projects/${pid}/dashboard`)}
      />

      {/* 新建项目弹窗 */}
      <Modal
        title="新建项目"
        open={createModalOpen}
        onOk={handleCreateProject}
        onCancel={() => setCreateModalOpen(false)}
        okText="创建"
        cancelText="取消"
      >
        <Space direction="vertical" className="w-full">
          <span className="text-sm text-gray-500">项目名称</span>
          <Input
            value={newProjectName}
            onChange={(e) => setNewProjectName(e.target.value)}
            placeholder="输入项目名称"
            onPressEnter={handleCreateProject}
          />
        </Space>
      </Modal>
    </div>
  );
}
