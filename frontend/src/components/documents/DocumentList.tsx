// ============================================================
// 文档列表表格
// ============================================================

import { Table, Tag, Button, Popconfirm, Space } from 'antd';
import { DeleteOutlined, ReloadOutlined, FileTextOutlined } from '@ant-design/icons';
import type { Document } from '../../types';
import type { ColumnsType } from 'antd/es/table';
import ParseProgress from './ParseProgress';
import { useDocumentStore } from '../../stores/documentStore';

interface DocumentListProps {
  documents: Document[];
  total: number;
  loading?: boolean;
  page?: number;
  pageSize?: number;
  onPageChange?: (page: number, pageSize: number) => void;
  onDelete?: (docId: string) => void;
  onRetry?: (docId: string) => void;
}

const statusMap: Record<string, { color: string; label: string }> = {
  completed: { color: 'success', label: '已完成' },
  processing: { color: 'processing', label: '处理中' },
  parsing: { color: 'processing', label: '解析中' },
  chunking: { color: 'processing', label: '切片中' },
  indexing: { color: 'processing', label: '索引中' },
  uploaded: { color: 'warning', label: '已上传' },
  queued: { color: 'warning', label: '排队中' },
  failed: { color: 'error', label: '失败' },
  soft_deleted: { color: 'default', label: '已删除' },
};

export default function DocumentList({
  documents,
  total,
  loading = false,
  page = 1,
  pageSize = 20,
  onPageChange,
  onDelete,
  onRetry,
}: DocumentListProps) {
  const { uploadProgress } = useDocumentStore();

  const formatFileSize = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  const columns: ColumnsType<Document> = [
    {
      title: '文件名',
      dataIndex: 'filename',
      key: 'filename',
      render: (text: string) => (
        <span className="flex items-center gap-2">
          <FileTextOutlined className="text-blue-500" />
          {text}
        </span>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 120,
      render: (status: string) => {
        const info = statusMap[status] || { color: 'default', label: status };
        return <Tag color={info.color}>{info.label}</Tag>;
      },
    },
    {
      title: '大小',
      dataIndex: 'file_size',
      key: 'file_size',
      width: 100,
      render: (size: number) => formatFileSize(size),
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 160,
      render: (text: string) => {
        const date = new Date(text);
        return date.toLocaleDateString('zh-CN', {
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
        });
      },
    },
    {
      title: '操作',
      key: 'actions',
      width: 100,
      render: (_: unknown, record: Document) => (
        <Space>
          {record.status === 'failed' && (
            <Button
              type="link"
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => onRetry?.(record.doc_id)}
            >
              重试
            </Button>
          )}
          <Popconfirm
            title="确定删除此文档？"
            description="删除后数据将无法恢复"
            onConfirm={() => onDelete?.(record.doc_id)}
            okText="删除"
            cancelText="取消"
          >
            <Button type="link" size="small" danger icon={<DeleteOutlined />}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <Table
        columns={columns}
        dataSource={documents}
        rowKey="doc_id"
        loading={loading}
        pagination={{
          current: page,
          pageSize,
          total,
          onChange: onPageChange,
          showSizeChanger: true,
          showTotal: (t) => `共 ${t} 条文档`,
        }}
        expandable={{
          expandedRowRender: (record) => {
            // 仅解析中的文档显示进度
            const progress = uploadProgress.get(record.task_chain_id);
            if (progress && record.status !== 'completed' && record.status !== 'failed') {
              return <ParseProgress progress={progress} />;
            }
            if (record.status === 'failed' && record.error_message) {
              return <span className="text-red-500 text-sm">{record.error_message}</span>;
            }
            return null;
          },
          rowExpandable: (record) =>
            record.status !== 'completed' && record.status !== 'uploaded' && record.status !== 'queued',
        }}
      />
    </div>
  );
}
