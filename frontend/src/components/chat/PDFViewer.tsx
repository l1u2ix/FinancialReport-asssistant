// ============================================================
// 单文档 PDF 查看器（引用原文跳转用）
// 复用 DualPDFViewer 的渲染核心，改为单栏 + 支持初始页码定位
// ============================================================

import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Select, Spin } from 'antd';
import * as pdfjsLib from 'pdfjs-dist';
import pdfjsWorker from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { documentApi } from '../../services/documentApi';

// 配置 Worker — Vite ?url 导入确保正确的资源路径
pdfjsLib.GlobalWorkerOptions.workerSrc = pdfjsWorker;

interface PDFViewerProps {
  docId: string;
  /** 初始页码（引用跳转的目标页），默认 1 */
  initialPage?: number;
}

interface PDFViewerState {
  pdf: pdfjsLib.PDFDocumentProxy | null;
  currentPage: number;
  totalPages: number;
  scale: number;
  loading: boolean;
  /** 加载错误信息（文件缺失/404 时显示友好提示） */
  error: string | null;
}

export default function PDFViewer({ docId, initialPage = 1 }: PDFViewerProps) {
  const [state, setState] = useState<PDFViewerState>({
    pdf: null,
    currentPage: 1,
    totalPages: 0,
    scale: 1.0,
    loading: false,
    error: null,
  });
  const canvasRef = useRef<HTMLCanvasElement>(null);

  // 加载 PDF 并定位到引用页码
  useEffect(() => {
    if (!docId) return;
    loadPDF(docId, initialPage);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docId, initialPage]);

  const loadPDF = async (id: string, targetPage: number) => {
    setState(prev => ({ ...prev, loading: true, error: null }));

    try {
      // 获取 PDF 文件 URL（需带 Auth header）
      const url = documentApi.getDocumentFileUrl(id);
      const token = localStorage.getItem('access_token');

      const loadingTask = pdfjsLib.getDocument({
        url,
        httpHeaders: { Authorization: `Bearer ${token}` },
      });

      const pdf = await loadingTask.promise;

      // 定位到目标页码（越界时收敛到有效范围）
      const page = Math.min(Math.max(targetPage, 1), pdf.numPages);

      setState({
        pdf,
        currentPage: page,
        totalPages: pdf.numPages,
        scale: 1.0,
        loading: false,
        error: null,
      });

      renderPage(pdf, page, 1.0);
    } catch (error) {
      console.error('Failed to load PDF:', error);
      // [防御] 文件缺失/404 时显示友好提示，避免空白窗口
      setState(prev => ({
        ...prev,
        loading: false,
        error: '无法加载原文文件（文件可能已被删除或不存在）。',
      }));
    }
  };

  // 渲染指定页面
  const renderPage = async (
    pdf: pdfjsLib.PDFDocumentProxy,
    pageNum: number,
    scale: number
  ) => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const page = await pdf.getPage(pageNum);
    const viewport = page.getViewport({ scale });

    const context = canvas.getContext('2d');
    if (!context) return;

    canvas.height = viewport.height;
    canvas.width = viewport.width;

    await page.render({ canvasContext: context, viewport }).promise;
  };

  // 翻页
  const goToPage = (pageNum: number) => {
    if (pageNum < 1 || pageNum > state.totalPages || !state.pdf) return;
    setState(prev => ({ ...prev, currentPage: pageNum }));
    renderPage(state.pdf, pageNum, state.scale);
  };

  // 缩放
  const setScale = (scale: number) => {
    setState(prev => ({ ...prev, scale }));
    if (state.pdf) {
      renderPage(state.pdf, state.currentPage, scale);
    }
  };

  return (
    <div className="pdf-viewer border border-gray-200 rounded-lg overflow-hidden">
      {/* 控制栏 */}
      <div className="pdf-controls p-2 bg-gray-50 border-b flex items-center justify-between">
        <span className="text-sm font-medium text-gray-600">原文查看</span>
        <div className="flex items-center gap-1">
          <Button
            size="small"
            onClick={() => goToPage(state.currentPage - 1)}
            disabled={state.currentPage <= 1}
          >
            上一页
          </Button>
          <span className="text-xs text-gray-500 mx-1">
            第 {state.currentPage} / {state.totalPages} 页
          </span>
          <Button
            size="small"
            onClick={() => goToPage(state.currentPage + 1)}
            disabled={state.currentPage >= state.totalPages}
          >
            下一页
          </Button>
          <Select
            size="small"
            value={state.scale}
            onChange={(value) => setScale(value)}
            style={{ width: 80 }}
            options={[
              { label: '50%', value: 0.5 },
              { label: '100%', value: 1.0 },
              { label: '150%', value: 1.5 },
              { label: '200%', value: 2.0 },
            ]}
          />
        </div>
      </div>
      {/* PDF 画布 / 加载中 / 错误提示 */}
      <div
        className="overflow-auto flex justify-center p-2 bg-gray-100"
        style={{ maxHeight: '70vh' }}
      >
        {state.loading ? (
          <Spin className="my-20" />
        ) : state.error ? (
          <Alert type="warning" showIcon message={state.error} className="my-10" />
        ) : (
          <canvas ref={canvasRef} />
        )}
      </div>
    </div>
  );
}
