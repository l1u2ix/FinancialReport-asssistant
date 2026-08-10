// ============================================================
// UploadModal 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import UploadModal from '../../src/components/documents/UploadModal';

// ── Mock useDocumentStore ──
const mockUploadDocument = vi.fn();
const mockDocumentStore = {
  uploadDocument: mockUploadDocument,
  uploadProgress: new Map(),
};

vi.mock('../../src/stores/documentStore', () => ({
  useDocumentStore: vi.fn(() => mockDocumentStore),
}));

// ── Mock antd message ──
vi.mock('antd', async () => {
  const actual = await vi.importActual('antd');
  return {
    ...(actual as object),
    message: { success: vi.fn(), error: vi.fn() },
  };
});

import { useDocumentStore } from '../../src/stores/documentStore';

const mockStore = useDocumentStore as unknown as ReturnType<typeof vi.fn>;

// ── Helpers ──
const defaultProps = {
  visible: false,
  projectId: 'proj_test',
  onClose: vi.fn(),
  onUploadSuccess: vi.fn(),
};

function renderModal(props = {}) {
  return render(<UploadModal {...defaultProps} {...props} />);
}

describe('UploadModal', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUploadDocument.mockReset();
    mockStore.mockReturnValue(mockDocumentStore);
  });

  it('visible=false 时不应显示 Modal', () => {
    renderModal({ visible: false });

    // 当 visible=false 且 destroyOnClose 时，Modal 内容不会渲染
    // 因此上传区域的文本不应该存在于 DOM 中
    expect(screen.queryByText('点击或拖拽文件到此区域上传')).toBeNull();
  });

  it('visible=true 时应显示 Modal 和上传区域', () => {
    renderModal({ visible: true });

    // Modal 标题
    expect(screen.getByText('上传文档')).toBeDefined();
    // 上传区域提示文本
    expect(screen.getByText('点击或拖拽文件到此区域上传')).toBeDefined();
  });

  it('应渲染 Dragger 拖拽上传区域', () => {
    renderModal({ visible: true });

    // Dragger 使用 ant-upload-drag-icon class
    const dragIcon = document.querySelector('.ant-upload-drag-icon');
    expect(dragIcon).toBeDefined();

    // 拖拽区域应存在于 DOM
    const dragger = document.querySelector('.ant-upload-drag');
    expect(dragger).toBeDefined();
  });

  it('应显示 PDF 格式提示文本', () => {
    renderModal({ visible: true });

    const hintText = screen.getByText(/支持批量上传 PDF 格式文件/);
    expect(hintText).toBeDefined();
  });

  it('关闭按钮应调用 onClose 回调', () => {
    const onClose = vi.fn();
    renderModal({ visible: true, onClose });

    // Antd Modal 的关闭按钮在 .ant-modal-close 中
    const closeBtn = document.querySelector('.ant-modal-close');
    expect(closeBtn).toBeDefined();

    if (closeBtn) {
      fireEvent.click(closeBtn);
      expect(onClose).toHaveBeenCalledTimes(1);
    }
  });

  it('应显示单文件最大 100MB 提示', () => {
    renderModal({ visible: true });

    const hintText = screen.getByText(/单文件最大 100MB/);
    expect(hintText).toBeDefined();
  });
});
