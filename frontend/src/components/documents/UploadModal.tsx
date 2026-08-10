// ============================================================
// 上传弹窗组件
// ============================================================

import { Modal, Upload, message } from 'antd';
import { InboxOutlined } from '@ant-design/icons';
import type { UploadProps } from 'antd';
import { useDocumentStore } from '../../stores/documentStore';

const { Dragger } = Upload;

interface UploadModalProps {
  visible: boolean;
  projectId: string;
  onClose: () => void;
  onUploadSuccess?: () => void;
}

export default function UploadModal({
  visible,
  projectId,
  onClose,
  onUploadSuccess,
}: UploadModalProps) {
  const { uploadDocument } = useDocumentStore();

  const uploadProps: UploadProps = {
    name: 'file',
    multiple: true,
    accept: '.pdf',
    showUploadList: true,
    beforeUpload: (file) => {
      const maxSize = 100 * 1024 * 1024;
      if (file.size > maxSize) {
        message.error(`文件 "${file.name}" 大小不能超过 100MB`);
        return Upload.LIST_IGNORE;
      }
      if (file.type !== 'application/pdf') {
        message.error(`文件 "${file.name}" 不是 PDF 格式`);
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
    <Modal
      title="上传文档"
      open={visible}
      onCancel={onClose}
      footer={null}
      width={600}
      destroyOnClose
    >
      <Dragger {...uploadProps}>
        <p className="ant-upload-drag-icon">
          <InboxOutlined />
        </p>
        <p className="ant-upload-text">点击或拖拽文件到此区域上传</p>
        <p className="ant-upload-hint text-gray-400">
          支持批量上传 PDF 格式文件，单文件最大 100MB。上传后自动开始解析。
        </p>
      </Dragger>
    </Modal>
  );
}
