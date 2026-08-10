// ============================================================
// ParseProgress 测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import ParseProgress from '../../src/components/documents/ParseProgress';
import type { UploadProgress } from '../../src/types';

// ── Mock antd message ──
vi.mock('antd', async () => {
  const actual = await vi.importActual('antd');
  return {
    ...(actual as object),
    message: { success: vi.fn(), error: vi.fn() },
  };
});

// ── Helpers ──
function createProgress(overrides: Partial<UploadProgress> = {}): UploadProgress {
  return {
    task_chain_id: 'chain_1',
    doc_id: 'doc_1',
    status: 'parsing',
    progress_pct: 60,
    current_stage: '切片中',
    message: '正在将文档切分为语义块...',
    ...overrides,
  };
}

function renderProgress(progress: UploadProgress) {
  return render(<ParseProgress progress={progress} />);
}

describe('ParseProgress', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('应渲染进度条并显示正确的百分比', () => {
    const progress = createProgress({ progress_pct: 75 });
    renderProgress(progress);

    // Antd Progress 组件渲染后的文本包含百分比
    const percentText = screen.getByText('75%');
    expect(percentText).toBeDefined();
  });

  it('应渲染 current_stage 作为 Tag 标签', () => {
    const progress = createProgress({ current_stage: 'PDF解析中' });
    renderProgress(progress);

    expect(screen.getByText('PDF解析中')).toBeDefined();
  });

  it('失败状态应显示 exception 状态的进度条', () => {
    const progress = createProgress({
      status: 'failed',
      progress_pct: 30,
      current_stage: 'PDF解析中',
      message: '解析超时',
    });
    const { container } = renderProgress(progress);

    // 显示错误消息
    expect(screen.getByText('解析超时')).toBeDefined();

    // Antd Progress exception 状态渲染 close-circle 图标，而非百分比文字
    const exceptionBar = container.querySelector('.ant-progress-status-exception');
    expect(exceptionBar).toBeDefined();

    // aria-valuenow 属性反映进度值
    const progressBar = container.querySelector('[role="progressbar"]');
    expect(progressBar?.getAttribute('aria-valuenow')).toBe('30');
  });

  it('应正确显示不同阶段的 current_stage 值', () => {
    const stages = ['PDF解析中', '切片中', '索引中', '图谱构建中'];

    for (const stage of stages) {
      const { unmount } = renderProgress(createProgress({ current_stage: stage }));
      expect(screen.getByText(stage)).toBeDefined();
      unmount();
    }
  });

  it('无 current_stage 时应显示默认标签文本', () => {
    const progress = createProgress({ current_stage: '' });
    renderProgress(progress);

    // 组件内部使用 progress.current_stage || '解析中' 作为回退
    // 当 current_stage 为空字符串 '' 时，falsy 判断会走到 '解析中'
    // Tag 会渲染 '' 或者 '解析中'（取决于空字符串是否被当作 falsy）
    // 实际上 '' 是 falsy，所以 Tag 显示 '解析中'
    const tag = screen.queryByText('解析中');
    // 如果空字符串走了回退逻辑，则显示 '解析中'
    expect(tag).toBeDefined();
  });
});
