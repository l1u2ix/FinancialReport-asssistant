// ============================================================
// 解析进度条组件
// [适配后端] 使用 progress_pct 和 current_stage
// ============================================================

import { Progress, Tag, Space } from 'antd';
import type { UploadProgress } from '../../types';

interface ParseProgressProps {
  progress: UploadProgress;
}

const stageColorMap: Record<string, string> = {
  'PDF解析中': 'blue',
  '切片中': 'cyan',
  '索引中': 'geekblue',
  '图谱构建中': 'purple',
};

export default function ParseProgress({ progress }: ParseProgressProps) {
  const tagColor = stageColorMap[progress.current_stage] || 'processing';

  return (
    <div className="py-2 px-4">
      <Space direction="vertical" className="w-full" size="small">
        <div className="flex items-center gap-2">
          <Tag color={tagColor}>{progress.current_stage || '解析中'}</Tag>
          <span className="text-gray-500 text-sm">{progress.message}</span>
        </div>
        <Progress
          percent={Math.round(progress.progress_pct)}
          status={progress.status === 'failed' ? 'exception' : 'active'}
          size="small"
        />
      </Space>
    </div>
  );
}
