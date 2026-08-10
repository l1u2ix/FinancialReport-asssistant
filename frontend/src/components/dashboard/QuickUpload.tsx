// ============================================================
// 快速上传组件
// ============================================================

import { Upload, Card, message } from 'antd';
import { InboxOutlined } from '@ant-design/icons';
import type { UploadProps } from 'antd';
import { useDocumentStore } from '../../stores/documentStore';

const { Dragger } = Upload;

interface QuickUploadProps {
  projectId: string;
  onUploadSuccess?: () => void;
}

export default function QuickUpload({ projectId, onUploadSuccess }: QuickUploadProps) {
  const { uploadDocument } = useDocumentStore();

  const uploadProps: UploadProps = {
    name: 'file',
    multiple: false,
    accept: '.pdf',
    maxCount: 1,
    showUploadList: false,
    beforeUpload: (file) => {
      // 文件大小检查
      const maxSize = 100 * 1024 * 1024; // 100MB
      if (file.size > maxSize) {
        message.error('文件大小不能超过 100MB');
        return Upload.LIST_IGNORE;
      }
      // 文件类型检查
      if (file.type !== 'application/pdf') {
        message.error('仅支持 PDF 格式文件');
        return Upload.LIST_IGNORE;
      }
      return true;
    },
    customRequest: async (options) => {
      const { file, onSuccess, onError } = options;
      try {
        await uploadDocument(file as File, projectId);
        onSuccess?.(file);
        onUploadSuccess?.();
      } catch (err) {
        onError?.(err as Error);
      }
    },
  };

  return (
    <Card title="快速上传" className="mb-4">
      <Dragger {...uploadProps}>
        <p className="ant-upload-drag-icon">
          <InboxOutlined />
        </p>
        <p className="ant-upload-text">点击或拖拽文件到此区域上传</p>
        <p className="ant-upload-hint text-gray-400">
          支持 PDF 格式，单文件最大 100MB
        </p>
      </Dragger>
    </Card>
  );
}
