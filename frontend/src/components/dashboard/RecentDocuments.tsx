// ============================================================
// 最近文档列表
// ============================================================

import { Card, Table, Tag, Button, Empty } from 'antd';
import { FileTextOutlined, RightOutlined } from '@ant-design/icons';
import type { Document } from '../../types';
import type { ColumnsType } from 'antd/es/table';

interface RecentDocumentsProps {
  documents: Document[];
  onViewAll: () => void;
  onDocumentClick?: (docId: string) => void;
}

const statusMap: Record<string, { color: string; label: string }> = {
  completed: { color: 'success', label: '已完成' },
  parsing: { color: 'processing', label: '解析中' },
  chunking: { color: 'processing', label: '切片中' },
  indexing: { color: 'processing', label: '索引中' },
  uploaded: { color: 'warning', label: '已上传' },
  queued: { color: 'warning', label: '排队中' },
  failed: { color: 'error', label: '失败' },
};

export default function RecentDocuments({
  documents,
  onViewAll,
  onDocumentClick,
}: RecentDocumentsProps) {
  const columns: ColumnsType<Document> = [
    {
      title: '文件名',
      dataIndex: 'filename',
      key: 'filename',
      render: (text: string, record: Document) => (
        <Button
          type="link"
          className="p-0"
          icon={<FileTextOutlined />}
          onClick={() => onDocumentClick?.(record.doc_id)}
        >
          {text}
        </Button>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      width: 100,
      render: (status: string) => {
        const info = statusMap[status] || { color: 'default', label: status };
        return <Tag color={info.color}>{info.label}</Tag>;
      },
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 160,
      render: (text: string) => {
        const date = new Date(text);
        return date.toLocaleDateString('zh-CN', {
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
        });
      },
    },
  ];

  return (
    <Card
      title="最近文档"
      extra={
        <Button type="link" icon={<RightOutlined />} onClick={onViewAll}>
          查看全部
        </Button>
      }
      className="mb-4"
    >
      {documents.length === 0 ? (
        <Empty description="暂无文档" />
      ) : (
        <Table
          columns={columns}
          dataSource={documents}
          rowKey="doc_id"
          pagination={false}
          size="small"
          showHeader={false}
        />
      )}
    </Card>
  );
}
