// ============================================================
// 双栏 PDF 查看器
// 严格按照详细设计文档 4.2.5 节代码实现
// ============================================================

import { useState, useEffect, useRef } from 'react';
import { Button, Select, Spin } from 'antd';
import * as pdfjsLib from 'pdfjs-dist';
import pdfjsWorker from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { documentApi } from '../../services/documentApi';

// 配置 Worker — Vite ?url 导入确保正确的资源路径
pdfjsLib.GlobalWorkerOptions.workerSrc = pdfjsWorker;

interface DualPDFViewerProps {
  leftDocId: string;
  rightDocId: string;
  syncScroll: boolean;
}

interface PDFViewerState {
  pdf: pdfjsLib.PDFDocumentProxy | null;
  currentPage: number;
  totalPages: number;
  scale: number;
  loading: boolean;
}

export default function DualPDFViewer({
  leftDocId,
  rightDocId,
  syncScroll,
}: DualPDFViewerProps) {
  const [leftState, setLeftState] = useState<PDFViewerState>({
    pdf: null, currentPage: 1, totalPages: 0, scale: 1.0, loading: false,
  });
  const [rightState, setRightState] = useState<PDFViewerState>({
    pdf: null, currentPage: 1, totalPages: 0, scale: 1.0, loading: false,
  });

  const leftCanvasRef = useRef<HTMLCanvasElement>(null!);
  const rightCanvasRef = useRef<HTMLCanvasElement>(null!);
  const leftScrollRef = useRef<HTMLDivElement>(null!);
  const rightScrollRef = useRef<HTMLDivElement>(null!);
  const isSyncingRef = useRef(false); // 防止同步滚动循环触发

  // 加载左侧 PDF
  useEffect(() => {
    if (!leftDocId) return;
    loadPDF(leftDocId, 'left');
  }, [leftDocId]);

  // 加载右侧 PDF
  useEffect(() => {
    if (!rightDocId) return;
    loadPDF(rightDocId, 'right');
  }, [rightDocId]);

  // 加载 PDF 文档
  const loadPDF = async (docId: string, side: 'left' | 'right') => {
    const setState = side === 'left' ? setLeftState : setRightState;
    setState(prev => ({ ...prev, loading: true }));

    try {
      // 获取 PDF 文件 URL（需带 Auth header）
      const url = documentApi.getDocumentFileUrl(docId);
      const token = localStorage.getItem('access_token');

      const loadingTask = pdfjsLib.getDocument({
        url,
        httpHeaders: { Authorization: `Bearer ${token}` },
      });

      const pdf = await loadingTask.promise;

      // [优化] 默认按面板宽度自适应缩放（fit-to-width），
      // 财报正文文字密集，1.0 缩放偏小看不清，按宽度铺满后字号可读。
      const initialScale = await computeFitScale(pdf, 1, side);

      setState({
        pdf,
        currentPage: 1,
        totalPages: pdf.numPages,
        scale: initialScale,
        loading: false,
      });

      // 渲染第一页
      renderPage(pdf, 1, initialScale, side);
    } catch (error) {
      console.error('Failed to load PDF:', error);
      setState(prev => ({ ...prev, loading: false }));
    }
  };

  // 渲染指定页面
  const renderPage = async (
    pdf: pdfjsLib.PDFDocumentProxy,
    pageNum: number,
    scale: number,
    side: 'left' | 'right'
  ) => {
    const canvasRef = side === 'left' ? leftCanvasRef : rightCanvasRef;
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

  // 翻页 + 同步滚动
  const goToPage = (side: 'left' | 'right', pageNum: number) => {
    const state = side === 'left' ? leftState : rightState;
    const setState = side === 'left' ? setLeftState : setRightState;

    if (pageNum < 1 || pageNum > state.totalPages || !state.pdf) return;

    setState(prev => ({ ...prev, currentPage: pageNum }));
    renderPage(state.pdf, pageNum, state.scale, side);

    // 同步滚动：按页码同步，使用 isSyncingRef 防止循环触发
    if (syncScroll && !isSyncingRef.current) {
      isSyncingRef.current = true;
      const otherSide = side === 'left' ? 'right' : 'left';
      const otherState = otherSide === 'left' ? leftState : rightState;
      const otherSetState = otherSide === 'left' ? setLeftState : setRightState;

      if (otherState.pdf && otherState.currentPage !== pageNum) {
        const targetPage = Math.min(pageNum, otherState.totalPages);
        otherSetState(prev => ({ ...prev, currentPage: targetPage }));
        renderPage(otherState.pdf, targetPage, otherState.scale, otherSide);
      }

      setTimeout(() => { isSyncingRef.current = false; }, 100);
    }
  };

  // 缩放
  const setScale = (side: 'left' | 'right', scale: number) => {
    const state = side === 'left' ? leftState : rightState;
    const setState = side === 'left' ? setLeftState : setRightState;

    setState(prev => ({ ...prev, scale }));
    if (state.pdf) {
      renderPage(state.pdf, state.currentPage, scale, side);
    }
  };

  // 计算"按面板宽度铺满"的缩放比例（限制在 100%~400%）。
  // 下限 1.0：确保自适应不会把页面缩得比默认还小（用户诉求是放大）。
  const computeFitScale = async (
    pdf: pdfjsLib.PDFDocumentProxy,
    pageNum: number,
    side: 'left' | 'right'
  ): Promise<number> => {
    const scrollEl = side === 'left' ? leftScrollRef.current : rightScrollRef.current;
    if (!scrollEl) return 1.0;
    // p-2 内边距各 8px，可读宽度 = clientWidth - 16
    const containerWidth = scrollEl.clientWidth - 16;
    if (containerWidth <= 0) return 1.0;
    try {
      const page = await pdf.getPage(pageNum);
      const baseViewport = page.getViewport({ scale: 1 });
      if (!baseViewport.width) return 1.0;
      return Math.max(1.0, Math.min(4.0, containerWidth / baseViewport.width));
    } catch {
      return 1.0;
    }
  };

  // 一键适配面板宽度（手动缩放后可重新铺满）
  const fitToWidth = async (side: 'left' | 'right') => {
    const state = side === 'left' ? leftState : rightState;
    const setState = side === 'left' ? setLeftState : setRightState;
    if (!state.pdf) return;
    const scale = await computeFitScale(state.pdf, state.currentPage, side);
    setState(prev => ({ ...prev, scale }));
    renderPage(state.pdf, state.currentPage, scale, side);
  };

  const renderPdfPanel = (
    state: PDFViewerState,
    side: 'left' | 'right',
    canvasRef: React.RefObject<HTMLCanvasElement>,
    label: string
  ) => (
    <div className="pdf-panel flex-1 border border-gray-200 rounded-lg overflow-hidden">
      <div className="pdf-controls p-2 bg-gray-50 border-b flex items-center justify-between gap-2 flex-wrap">
        <span className="text-sm font-medium text-gray-600">{label}</span>
        <div className="flex items-center gap-1">
          <Button size="small" onClick={() => goToPage(side, state.currentPage - 1)}>
            上一页
          </Button>
          <span className="text-xs text-gray-500 mx-1">
            第 {state.currentPage} / {state.totalPages} 页
          </span>
          <Button size="small" onClick={() => goToPage(side, state.currentPage + 1)}>
            下一页
          </Button>
          <Button size="small" onClick={() => fitToWidth(side)}>适配宽度</Button>
          <Select
            size="small"
            value={state.scale}
            onChange={(value) => setScale(side, value)}
            style={{ width: 90 }}
            options={[
              { label: '50%', value: 0.5 },
              { label: '75%', value: 0.75 },
              { label: '100%', value: 1.0 },
              { label: '150%', value: 1.5 },
              { label: '200%', value: 2.0 },
              { label: '300%', value: 3.0 },
              { label: '400%', value: 4.0 },
            ]}
          />
        </div>
      </div>
      <div
        ref={side === 'left' ? leftScrollRef : rightScrollRef}
        className="overflow-auto p-2 bg-gray-100"
        style={{ height: 'calc(100vh - 380px)' }}
      >
        {state.loading ? (
          <div className="flex justify-center my-20">
            <Spin />
          </div>
        ) : (
          <canvas ref={canvasRef} />
        )}
      </div>
    </div>
  );

  return (
    <div className="dual-pdf-viewer flex gap-4">
      {renderPdfPanel(leftState, 'left', leftCanvasRef, '左侧文档')}
      {renderPdfPanel(rightState, 'right', rightCanvasRef, '右侧文档')}
    </div>
  );
}
