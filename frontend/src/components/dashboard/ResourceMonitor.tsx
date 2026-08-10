// ============================================================
// 系统资源监控卡片
// [适配后端] HealthResponse: {overall, components: [{name, healthy, latency_ms, detail}], ...}
// ============================================================

import { Card, Statistic, Row, Col, Tag, Badge, Button } from 'antd';
import {
  ReloadOutlined,
  CheckCircleFilled,
  CloseCircleFilled,
} from '@ant-design/icons';
import type { HealthStatus } from '../../types';

interface ResourceMonitorProps {
  healthStatus: HealthStatus | null;
  loading?: boolean;
  onRefresh?: () => void;
}

export default function ResourceMonitor({
  healthStatus,
  loading = false,
  onRefresh,
}: ResourceMonitorProps) {
  const isHealthy = healthStatus?.overall === 'healthy';
  const isDegraded = healthStatus?.overall === 'degraded';

  return (
    <Card
      title="系统资源监控"
      extra={
        <Button
          icon={<ReloadOutlined />}
          loading={loading}
          onClick={onRefresh}
          size="small"
        >
          刷新
        </Button>
      }
      className="mb-4"
    >
      {/* 系统指标 */}
      {healthStatus && (
        <Row gutter={16} className="mb-4">
          <Col span={6}>
            <Statistic
              title="内存使用率"
              value={healthStatus.system_memory_pct * 100}
              precision={1}
              suffix="%"
              valueStyle={{
                color: healthStatus.system_memory_pct > 0.9 ? '#ff4d4f' : '#1677ff',
              }}
            />
          </Col>
          <Col span={6}>
            <Statistic
              title="GPU 显存"
              value={`${healthStatus.gpu_vram_used_mb.toFixed(0)}MB`}
              precision={0}
              valueStyle={{
                color:
                  healthStatus.gpu_vram_used_mb / healthStatus.gpu_vram_total_mb > 0.9
                    ? '#ff4d4f'
                    : '#1677ff',
              }}
            />
          </Col>
          <Col span={6}>
            <Statistic
              title="GPU 总显存"
              value={`${healthStatus.gpu_vram_total_mb.toFixed(0)}MB`}
              precision={0}
            />
          </Col>
          <Col span={6}>
            <Statistic
              title="磁盘剩余"
              value={healthStatus.disk_free_gb}
              precision={1}
              suffix="GB"
            />
          </Col>
        </Row>
      )}

      {/* 组件状态 */}
      <div>
        <div className="flex items-center gap-2 mb-2">
          <Badge status={isHealthy ? 'success' : isDegraded ? 'warning' : 'error'} />
          <span className="text-sm font-medium">
            状态：{isHealthy ? '健康' : isDegraded ? '部分异常' : '不健康'}
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          {healthStatus?.components.map((comp) => (
            <Tag
              key={comp.name}
              icon={comp.healthy ? <CheckCircleFilled /> : <CloseCircleFilled />}
              color={comp.healthy ? 'success' : 'error'}
            >
              {comp.name}: {comp.healthy ? '正常' : '异常'}
              {comp.latency_ms > 0 && ` (${comp.latency_ms}ms)`}
            </Tag>
          ))}
          {!healthStatus && (
            <span className="text-gray-400 text-sm">点击刷新获取系统状态</span>
          )}
        </div>
      </div>
    </Card>
  );
}
