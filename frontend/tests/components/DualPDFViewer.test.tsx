// ============================================================
// DualPDFViewer 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import DualPDFViewer from '../../src/components/comparison/DualPDFViewer';

// Mock pdfjs-dist
vi.mock('pdfjs-dist', () => ({
  default: {
    GlobalWorkerOptions: {},
    getDocument: vi.fn(),
  },
  GlobalWorkerOptions: {},
  getDocument: vi.fn(),
}));

// Mock documentApi
vi.mock('../../src/services/documentApi', () => ({
  documentApi: {
    getDocumentFileUrl: vi.fn((docId: string) => `/api/v1/documents/${docId}/file`),
    getDocuments: vi.fn(),
    uploadDocument: vi.fn(),
    deleteDocument: vi.fn(),
    getDocumentStatus: vi.fn(),
  },
}));

import * as pdfjsLib from 'pdfjs-dist';
import { documentApi } from '../../src/services/documentApi';

// Mock localStorage
const storage: Record<string, string> = { access_token: 'mock-token' };
const localStorageMock = {
  getItem: vi.fn((key: string) => storage[key] ?? null),
  setItem: vi.fn((key: string, value: string) => { storage[key] = value; }),
  removeItem: vi.fn((key: string) => { delete storage[key]; }),
  clear: vi.fn(() => { Object.keys(storage).forEach(k => delete storage[k]); }),
  get length() { return Object.keys(storage).length; },
  key: vi.fn((index: number) => Object.keys(storage)[index] ?? null),
};
Object.defineProperty(window, 'localStorage', { value: localStorageMock, writable: true });

function createMockPdf(numPages = 5) {
  const mockPage = {
    getViewport: vi.fn(({ scale }: { scale: number }) => ({
      height: 792 * scale,
      width: 612 * scale,
    })),
    render: vi.fn(() => ({ promise: Promise.resolve() })),
  };

  const mockPdf = {
    numPages,
    getPage: vi.fn(() => Promise.resolve(mockPage)),
  };

  return { mockPdf, mockPage };
}

describe('DualPDFViewer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    const { mockPdf } = createMockPdf();
    // Default mock for getDocument: returns a loadingTask with promise
    (pdfjsLib.getDocument as ReturnType<typeof vi.fn>).mockReturnValue({
      promise: Promise.resolve(mockPdf),
    });
  });

  it('应渲染两个 PDF 面板（左侧文档/右侧文档）', async () => {
    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    await waitFor(() => {
      expect(screen.getByText('左侧文档')).toBeDefined();
      expect(screen.getByText('右侧文档')).toBeDefined();
    });
  });

  it('loadPDF 应为 leftDocId 调用', async () => {
    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    await waitFor(() => {
      expect(pdfjsLib.getDocument).toHaveBeenCalled();
    });

    // getDocumentFileUrl 应为两个 docId 都调用
    await waitFor(() => {
      expect(documentApi.getDocumentFileUrl).toHaveBeenCalledWith('doc_left');
      expect(documentApi.getDocumentFileUrl).toHaveBeenCalledWith('doc_right');
    });
  });

  it('loadPDF 应为 rightDocId 调用', async () => {
    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    await waitFor(() => {
      // getDocument 应该被调用了两次（左右各一次）
      expect(pdfjsLib.getDocument).toHaveBeenCalledTimes(2);
    });
  });

  it('应渲染翻页按钮', () => {
    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    // 左右各两个翻页按钮（上一页、下一页）
    const prevButtons = screen.getAllByText('上一页');
    const nextButtons = screen.getAllByText('下一页');
    expect(prevButtons.length).toBe(2);
    expect(nextButtons.length).toBe(2);
  });

  it('应渲染缩放 Select 下拉框', () => {
    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    // 左右各一个缩放选择器，默认选中 100% (1.0)，所以有两个 "100%"
    const scaleOptions = screen.getAllByText('100%');
    expect(scaleOptions.length).toBe(2);
  });

  it('空 docId 不加载 PDF', async () => {
    render(<DualPDFViewer leftDocId="" rightDocId="doc_right" syncScroll={false} />);

    await waitFor(() => {
      // leftDocId 为空，不应该为它调用 getDocumentFileUrl
      expect(documentApi.getDocumentFileUrl).not.toHaveBeenCalledWith('');
      // 但 rightDocId 有值，应调用
      expect(documentApi.getDocumentFileUrl).toHaveBeenCalledWith('doc_right');
    });
  });

  it('加载中状态应显示 Spin', async () => {
    // 让 PDF 加载延迟，以观察 loading 状态
    let resolvePdf: (value: any) => void;
    const loadingPromise = new Promise<any>((resolve) => {
      resolvePdf = resolve;
    });

    (pdfjsLib.getDocument as ReturnType<typeof vi.fn>).mockReturnValue({
      promise: loadingPromise,
    });

    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    // 等待 Spin 出现 - Ant Design Spin uses class ant-spin
    await waitFor(() => {
      const spinElements = document.querySelectorAll('.ant-spin');
      expect(spinElements.length).toBeGreaterThan(0);
    });

    // 完成加载
    const { mockPdf } = createMockPdf();
    resolvePdf!(mockPdf);
  });

  it('syncScroll 标志应传递给左右面板', async () => {
    const { rerender } = render(
      <DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={true} />
    );

    // 验证组件渲染无异常
    expect(screen.getByText('左侧文档')).toBeDefined();

    // 重新渲染关闭 syncScroll
    rerender(
      <DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />
    );

    expect(screen.getByText('左侧文档')).toBeDefined();
  });

  it('应显示页码信息', async () => {
    render(<DualPDFViewer leftDocId="doc_left" rightDocId="doc_right" syncScroll={false} />);

    await waitFor(() => {
      // 每个面板显示 "第 1 / 5 页"（默认 5 页的 mock）
      const pageInfo = screen.getAllByText(/第 \d+ \/ \d+ 页/);
      expect(pageInfo.length).toBe(2);
    });
  });
});
