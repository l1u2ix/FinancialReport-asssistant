// ============================================================
// 财报对比页面
// ============================================================

import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Typography, Select, Switch, Space } from 'antd';
import { useDocumentStore } from '../stores/documentStore';
import DualPDFViewer from '../components/comparison/DualPDFViewer';

const { Title } = Typography;

export default function ComparisonPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const { documents, fetchDocuments } = useDocumentStore();

  const [leftDocId, setLeftDocId] = useState<string>('');
  const [rightDocId, setRightDocId] = useState<string>('');
  const [syncScroll, setSyncScroll] = useState(true);

  useEffect(() => {
    if (projectId) {
      fetchDocuments(projectId, { page_size: 100 });
    }
  }, [projectId, fetchDocuments]);

  // 仅显示已解析完成的文档
  const completedDocs = documents.filter(d => d.status === 'completed');

  return (
    <div>
      <Title level={4} className="mb-4">财报对比</Title>

      {/* 文档选择 + 同步开关 */}
      <div className="flex items-center gap-4 mb-4 p-3 bg-gray-50 rounded-lg">
        <Space>
          <span className="text-sm text-gray-600">左侧文档：</span>
          <Select
            value={leftDocId || undefined}
            onChange={(val) => setLeftDocId(val)}
            placeholder="选择文档"
            style={{ width: 250 }}
            options={completedDocs.map(d => ({
              label: d.filename,
              value: d.doc_id,
            }))}
            allowClear
          />
        </Space>
        <Space>
          <span className="text-sm text-gray-600">右侧文档：</span>
          <Select
            value={rightDocId || undefined}
            onChange={(val) => setRightDocId(val)}
            placeholder="选择文档"
            style={{ width: 250 }}
            options={completedDocs.map(d => ({
              label: d.filename,
              value: d.doc_id,
            }))}
            allowClear
          />
        </Space>
        <Space>
          <span className="text-sm text-gray-600">同步滚动</span>
          <Switch checked={syncScroll} onChange={setSyncScroll} />
        </Space>
      </div>

      {/* 双栏 PDF 查看器 */}
      {leftDocId && rightDocId ? (
        <DualPDFViewer
          leftDocId={leftDocId}
          rightDocId={rightDocId}
          syncScroll={syncScroll}
        />
      ) : (
        <div className="text-center text-gray-400 py-20">
          请在左右两侧分别选择需要对比的文档
        </div>
      )}
    </div>
  );
}
