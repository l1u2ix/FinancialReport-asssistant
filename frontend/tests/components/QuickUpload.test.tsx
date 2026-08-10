// ============================================================
// QuickUpload 组件测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import QuickUpload from '../../src/components/dashboard/QuickUpload';

// ── Mock documentStore ──
const mockUploadDocument = vi.fn();

vi.mock('../../src/stores/documentStore', () => ({
  useDocumentStore: vi.fn(() => ({
    uploadDocument: mockUploadDocument,
    documents: [],
    loading: false,
    error: null,
  })),
}));

vi.mock('../../src/stores/authStore', () => ({
  useAuthStore: vi.fn(() => ({
    user: { user_id: 'u1', username: 'admin', role: 'admin', project_ids: [], permissions: [] },
    isAuthenticated: true,
  })),
}));

vi.mock('../../src/stores/uiStore', () => ({
  useUIStore: vi.fn(() => ({ notifications: [] })),
}));

// ── Tests ──
describe('QuickUpload', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUploadDocument.mockReset();
  });

  // ── 1. 渲染上传区域和 PDF 提示 ──
  it('应渲染上传区域并提示 PDF 格式', () => {
    render(<QuickUpload projectId="proj_test" />);

    // 标题
    expect(screen.getByText('快速上传')).toBeDefined();

    // PDF 格式提示
    expect(screen.getByText(/支持 PDF 格式/)).toBeDefined();

    // 拖拽上传提示
    expect(screen.getByText('点击或拖拽文件到此区域上传')).toBeDefined();

    // Upload icon (InboxOutlined) 关联的样式类
    const dragContainer = document.querySelector('.ant-upload-drag');
    expect(dragContainer).not.toBeNull();
  });

  // ── 2. 显示 100MB 限制 ──
  it('应显示单文件最大 100MB 限制', () => {
    render(<QuickUpload projectId="proj_test" />);

    // 100MB 限制文本
    const limitText = screen.getByText(/单文件最大 100MB/);
    expect(limitText).toBeDefined();
  });

  // ── 3. 显示文件类型提示 ──
  it('应显示 PDF 文件类型提示', () => {
    render(<QuickUpload projectId="proj_test" />);

    // 检查 hint 区域的 PDF 提示
    const hintElement = screen.getByText(/支持 PDF 格式，单文件最大 100MB/);
    expect(hintElement).toBeDefined();
    expect(hintElement.className).toContain('ant-upload-hint');
  });

  // ── 4. 上传区域是 Dragger 组件 ──
  it('应使用 ant-upload-drag（Dragger）作为上传区域', () => {
    render(<QuickUpload projectId="proj_test" />);

    // Dragger 组件渲染为 .ant-upload-drag 容器
    const draggerEl = document.querySelector('.ant-upload-drag');
    expect(draggerEl).not.toBeNull();

    // 区分普通 Upload 和 Dragger：Dragger 有 drag 类且有拖拽图标区域
    const dragIcon = document.querySelector('.ant-upload-drag-icon');
    expect(dragIcon).not.toBeNull();

    // InboxOutlined 图标
    const inboxIcon = document.querySelector('.anticon-inbox');
    expect(inboxIcon).not.toBeNull();
  });

  // ── 5. 组件接受 projectId prop ──
  it('应接收并使用 projectId prop（不报错）', () => {
    // 验证传入不同 projectId 时正常渲染
    const { rerender } = render(<QuickUpload projectId="proj_a" />);
    expect(screen.getByText('快速上传')).toBeDefined();

    // 使用不同 projectId 重新渲染
    rerender(<QuickUpload projectId="proj_b" />);
    expect(screen.getByText('快速上传')).toBeDefined();
    // 不抛错即组件正常接受 projectId prop
  });

  // ── 6. onUploadSuccess 可选 prop ──
  it('应支持可选 onUploadSuccess prop', () => {
    const onSuccess = vi.fn();

    // 传入 onUploadSuccess
    const { rerender } = render(
      <QuickUpload projectId="proj_test" onUploadSuccess={onSuccess} />
    );
    expect(screen.getByText('快速上传')).toBeDefined();

    // 不传入 onUploadSuccess 也不应报错
    rerender(<QuickUpload projectId="proj_test" />);
    expect(screen.getByText('快速上传')).toBeDefined();
  });
});
