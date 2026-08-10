// ============================================================
// 项目管理页面
// [待后端支持] 项目更新、成员管理 API 暂未实现
// ============================================================

import { useEffect } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { Typography, Card, Descriptions, Button, Modal, Empty, message } from 'antd';
import { ExclamationCircleOutlined } from '@ant-design/icons';
import { useProjectStore } from '../stores/projectStore';
import { useDocumentStore } from '../stores/documentStore';
import { useState } from 'react';

const { Title } = Typography;

export default function ProjectSettingsPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const { currentProject, fetchProjects, setCurrentProject, deleteProject } =
    useProjectStore();
  const { documents, fetchDocuments } = useDocumentStore();
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState(false);

  useEffect(() => {
    fetchProjects().then(() => {
      if (projectId) setCurrentProject(projectId);
    });
    if (projectId) fetchDocuments(projectId, { page_size: 100 });
  }, [projectId]);

  const handleDelete = async () => {
    if (!projectId) return;

    // 检查是否有正在解析的文档
    const processingDocs = documents.filter(
      d => d.status !== 'completed' && d.status !== 'failed'
    );
    if (processingDocs.length > 0) {
      message.warning(`有 ${processingDocs.length} 份文档正在解析中，请等待完成后再删除项目`);
      return;
    }

    await deleteProject(projectId);
    navigate('/dashboard');
  };

  return (
    <div>
      <Title level={4} className="mb-4">项目设置</Title>

      {/* 项目信息 */}
      <Card title="项目信息" className="mb-4">
        <Descriptions column={1} labelStyle={{ width: 120 }}>
          <Descriptions.Item label="项目名称">
            {currentProject?.name || projectId || '-'}
          </Descriptions.Item>
          <Descriptions.Item label="项目 ID">
            {currentProject?.project_id || projectId}
          </Descriptions.Item>
          <Descriptions.Item label="创建时间">
            {currentProject?.created_at
              ? new Date(currentProject.created_at).toLocaleString('zh-CN')
              : '-'}
          </Descriptions.Item>
          <Descriptions.Item label="文档数">
            {currentProject?.document_count || 0}
          </Descriptions.Item>
          <Descriptions.Item label="成员数">
            {currentProject?.member_count || 0}
          </Descriptions.Item>
        </Descriptions>
        {/* [待后端支持] 项目编辑功能 */}
        <div className="text-gray-400 text-xs mt-2">
          项目编辑功能待后端更新接口支持
        </div>
      </Card>

      {/* 成员管理 [待后端支持] */}
      <Card title="成员管理" className="mb-4">
        <Empty description="成员管理功能开发中，待后端 API 支持后启用" />
        <div className="text-gray-400 text-xs mt-2">
          [待后端支持] 后端暂无成员管理 API（members CRUD），此区域预留
        </div>
      </Card>

      {/* 危险区域 */}
      <Card title="危险区域" className="border-red-300">
        <div className="flex items-center justify-between">
          <div>
            <p className="font-medium text-red-600">删除项目</p>
            <p className="text-gray-500 text-sm">
              删除后项目下所有文档和会话将被永久删除，无法恢复
            </p>
          </div>
          <Button
            danger
            type="primary"
            icon={<ExclamationCircleOutlined />}
            onClick={() => setDeleteConfirmOpen(true)}
          >
            删除项目
          </Button>
        </div>

        <Modal
          title="确认删除项目"
          open={deleteConfirmOpen}
          onOk={handleDelete}
          onCancel={() => setDeleteConfirmOpen(false)}
          okText="确认删除"
          cancelText="取消"
          okButtonProps={{ danger: true }}
        >
          <p>确定要删除项目「{currentProject?.name || projectId}」吗？</p>
          <p className="text-red-500 text-sm">此操作不可撤销，项目下所有数据将被永久删除。</p>
        </Modal>
      </Card>
    </div>
  );
}
