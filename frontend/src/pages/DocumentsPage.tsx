// ============================================================
// 文档管理页面
// ============================================================

import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Button, Typography, Select } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useDocumentStore } from '../stores/documentStore';
import DocumentList from '../components/documents/DocumentList';
import UploadModal from '../components/documents/UploadModal';

const { Title } = Typography;

export default function DocumentsPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const { documents, total, loading, fetchDocuments, deleteDocument } = useDocumentStore();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [uploadModalOpen, setUploadModalOpen] = useState(false);

  useEffect(() => {
    if (projectId) {
      fetchDocuments(projectId, {
        page,
        page_size: pageSize,
        ...(statusFilter ? { status: statusFilter } : {}),
      });
    }
  }, [projectId, page, pageSize, statusFilter, fetchDocuments]);

  // 轮询：每 5 秒刷新列表，让处理中的文档状态实时更新
  useEffect(() => {
    if (!projectId) return;
    const hasProcessing = documents.some(
      d => d.status !== 'completed' && d.status !== 'failed'
    );
    if (!hasProcessing && documents.length > 0) return; // 全部完成，无需轮询

    const interval = setInterval(() => {
      fetchDocuments(projectId, {
        page: 1,
        page_size: pageSize,
        ...(statusFilter ? { status: statusFilter } : {}),
      });
    }, 5000);

    return () => clearInterval(interval);
  }, [projectId, documents, pageSize, statusFilter, fetchDocuments]);

  const handleDelete = async (docId: string) => {
    // store 内部已从本地列表移除，无需重新获取
    await deleteDocument(docId);
  };

  const handleUploadSuccess = () => {
    setUploadModalOpen(false);
    if (projectId) {
      fetchDocuments(projectId, { page: 1, page_size: pageSize });
    }
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <Title level={4} className="mb-0">文档管理</Title>
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => setUploadModalOpen(true)}
        >
          上传文档
        </Button>
      </div>

      {/* 筛选栏 */}
      <div className="mb-4">
        <Select
          allowClear
          placeholder="筛选状态"
          value={statusFilter || undefined}
          onChange={(value) => {
            setStatusFilter(value || '');
            setPage(1);
          }}
          style={{ width: 150 }}
          options={[
            { label: '全部', value: '' },
            { label: '已完成', value: 'completed' },
            { label: '解析中', value: 'parsing' },
            { label: '失败', value: 'failed' },
          ]}
        />
      </div>

      {/* 文档列表 */}
      <DocumentList
        documents={documents}
        total={total}
        loading={loading}
        page={page}
        pageSize={pageSize}
        onPageChange={(p, ps) => { setPage(p); setPageSize(ps); }}
        onDelete={handleDelete}
      />

      {/* 上传弹窗 */}
      <UploadModal
        visible={uploadModalOpen}
        projectId={projectId || ''}
        onClose={() => setUploadModalOpen(false)}
        onUploadSuccess={handleUploadSuccess}
      />
    </div>
  );
}
