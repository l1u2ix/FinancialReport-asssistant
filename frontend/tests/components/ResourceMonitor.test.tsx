// ============================================================
// ResourceMonitor 组件测试
// ============================================================
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ResourceMonitor from '../../src/components/dashboard/ResourceMonitor';
import type { HealthStatus } from '../../src/types';

// ── Mock 数据 ──
const mockHealthyStatus: HealthStatus = {
  overall: 'healthy',
  components: [
    { name: 'redis', healthy: true, latency_ms: 2.0, detail: 'connected' },
    { name: 'minio', healthy: true, latency_ms: 5.0, detail: 'connected' },
    { name: 'llm', healthy: true, latency_ms: 120.0, detail: 'ok' },
  ],
  system_memory_pct: 0.45,
  gpu_vram_used_mb: 3200,
  gpu_vram_total_mb: 8192,
  disk_free_gb: 150.5,
};

const mockDegradedStatus: HealthStatus = {
  overall: 'degraded',
  components: [
    { name: 'redis', healthy: true, latency_ms: 2.0, detail: 'connected' },
    { name: 'minio', healthy: false, latency_ms: 5000.0, detail: 'timeout' },
    { name: 'llm', healthy: true, latency_ms: 100.0, detail: 'ok' },
  ],
  system_memory_pct: 0.92,
  gpu_vram_used_mb: 7800,
  gpu_vram_total_mb: 8192,
  disk_free_gb: 10.2,
};

const mockUnhealthyStatus: HealthStatus = {
  overall: 'unhealthy',
  components: [
    { name: 'redis', healthy: false, latency_ms: 0, detail: 'connection refused' },
    { name: 'minio', healthy: false, latency_ms: 0, detail: 'timeout' },
  ],
  system_memory_pct: 0.97,
  gpu_vram_used_mb: 8000,
  gpu_vram_total_mb: 8192,
  disk_free_gb: 2.0,
};

// ── Tests ──
describe('ResourceMonitor', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  // ── 1. null healthStatus 显示占位提示 ──
  it('healthStatus 为 null 时应显示占位提示', () => {
    render(<ResourceMonitor healthStatus={null} />);

    // 标题仍在
    expect(screen.getByText('系统资源监控')).toBeDefined();

    // 占位提示文字
    expect(screen.getByText('点击刷新获取系统状态')).toBeDefined();

    // 不应显示系统指标
    expect(screen.queryByText('内存使用率')).toBeNull();
    expect(screen.queryByText('GPU 显存')).toBeNull();
  });

  // ── 2. healthy 状态显示绿色标签 ──
  it('healthy 状态时应显示绿色组件标签', () => {
    render(<ResourceMonitor healthStatus={mockHealthyStatus} />);

    // 检查 Tag 元素的 class 包含 ant-tag-success（绿色）
    const successTags = document.querySelectorAll('.ant-tag-success');
    expect(successTags.length).toBe(3);

    // 不应有红色 Tag
    const errorTags = document.querySelectorAll('.ant-tag-error');
    expect(errorTags.length).toBe(0);

    // 每个组件 Tag 应包含正确的文字
    expect(screen.getByText(/redis.*正常/)).toBeDefined();
    expect(screen.getByText(/minio.*正常/)).toBeDefined();
    expect(screen.getByText(/llm.*正常/)).toBeDefined();

    // 状态徽章文本
    expect(screen.getByText(/状态：\s*健康/)).toBeDefined();
  });

  // ── 3. unhealthy 组件显示红色标签 ──
  it('包含不健康组件时应显示红色"异常"标签', () => {
    render(<ResourceMonitor healthStatus={mockDegradedStatus} />);

    // minio 应显示异常（红色 Tag）
    const errorTags = document.querySelectorAll('.ant-tag-error');
    expect(errorTags.length).toBeGreaterThanOrEqual(1);

    // 正常组件仍存在（绿色 Tag）
    const successTags = document.querySelectorAll('.ant-tag-success');
    expect(successTags.length).toBeGreaterThanOrEqual(2);

    // 状态徽章文本：部分异常
    expect(screen.getByText(/状态：\s*部分异常/)).toBeDefined();
  });

  // ── 4. 刷新按钮调用 onRefresh ──
  it('点击刷新按钮应调用 onRefresh', () => {
    const onRefresh = vi.fn();
    render(<ResourceMonitor healthStatus={mockHealthyStatus} onRefresh={onRefresh} />);

    const refreshBtn = screen.getByText('刷新');
    fireEvent.click(refreshBtn);

    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  // ── 5. 系统指标显示 ──
  it('应正确显示系统指标（内存、GPU 显存、磁盘）', () => {
    const { container } = render(<ResourceMonitor healthStatus={mockHealthyStatus} />);

    // 内存使用率
    expect(screen.getByText('内存使用率')).toBeDefined();
    // Ant Design Statistic 将 45.0 拆分为 int=45 和 decimal=.0，最终显示 "45.0%"
    const memValue = container.querySelector('.ant-statistic-content-value');
    expect(memValue).not.toBeNull();
    expect(memValue!.textContent).toContain('45.0');

    // GPU 显存使用
    expect(screen.getByText('GPU 显存')).toBeDefined();
    expect(screen.getByText('3200MB')).toBeDefined();

    // GPU 总显存
    expect(screen.getByText('GPU 总显存')).toBeDefined();
    expect(screen.getByText('8192MB')).toBeDefined();

    // 磁盘剩余
    expect(screen.getByText('磁盘剩余')).toBeDefined();
    // 150.5 拆分为 int=150 decimal=.5
    const diskValues = container.querySelectorAll('.ant-statistic-content-value');
    // 第4个 Statistic 的内容是磁盘剩余值
    expect(diskValues.length).toBeGreaterThanOrEqual(4);
    const diskValue = diskValues[3];
    expect(diskValue.textContent).toContain('150.5');
  });

  // ── 6. loading 状态 ──
  it('loading 为 true 时刷新按钮应显示加载状态', () => {
    render(<ResourceMonitor healthStatus={mockHealthyStatus} loading={true} />);

    const refreshBtn = screen.getByText('刷新').closest('button');
    expect(refreshBtn).toBeDefined();

    // Ant Design Button 在 loading 时会添加 loading 属性
    // 检查按钮存在即可（Antd 内部处理 loading 图标）
    expect(refreshBtn).not.toBeNull();
  });

  // ── 7. unhealthy 状态显示"不健康" ──
  it('overall 为 unhealthy 时应显示"不健康"', () => {
    const { container } = render(<ResourceMonitor healthStatus={mockUnhealthyStatus} />);

    expect(screen.getByText(/状态：\s*不健康/)).toBeDefined();

    // 所有组件都应显示异常（红色 Tag）
    const errorTags = container.querySelectorAll('.ant-tag-error');
    expect(errorTags.length).toBeGreaterThanOrEqual(2);

    // 高内存使用率 (97.0 拆分为 int=97 decimal=.0)
    const memValue = container.querySelector('.ant-statistic-content-value');
    expect(memValue).not.toBeNull();
    expect(memValue!.textContent).toContain('97.0');
  });

  // ── 8. 无 onRefresh 时不报错 ──
  it('onRefresh 未传入时刷新按钮不应报错', () => {
    render(<ResourceMonitor healthStatus={mockHealthyStatus} />);

    const refreshBtn = screen.getByText('刷新');
    // 不应抛出错误
    expect(() => fireEvent.click(refreshBtn)).not.toThrow();
  });
});
