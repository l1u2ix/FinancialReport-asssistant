// ============================================================
// 流式回答渲染组件
// ============================================================

import { Avatar, Button, Spin } from 'antd';
import { RobotOutlined, CloseOutlined } from '@ant-design/icons';
import { renderMarkdown } from '../../utils/markdown';

interface StreamingAnswerProps {
  content: string;
  isStreaming: boolean;
  onCancel?: () => void;
}

export default function StreamingAnswer({
  content,
  isStreaming,
  onCancel,
}: StreamingAnswerProps) {
  if (!content && !isStreaming) return null;

  const html = renderMarkdown(content || '');

  return (
    <div className="flex gap-3 mb-4">
      {/* 头像 */}
      <Avatar icon={<RobotOutlined />} className="bg-green-500" size="small" />

      {/* 内容 */}
      <div className="max-w-[70%] rounded-lg px-4 py-2 bg-gray-100 text-gray-800">
        {isStreaming && !content && <Spin size="small" className="mr-2" />}
        <div
          className="markdown-body text-sm"
          dangerouslySetInnerHTML={{ __html: html }}
        />

        {isStreaming && (
          <div className="flex items-center gap-2 mt-2">
            <span className="inline-block w-2 h-2 bg-gray-400 rounded-full animate-pulse" />
            <span className="text-xs text-gray-400">生成中...</span>
            {onCancel && (
              <Button
                type="text"
                size="small"
                danger
                icon={<CloseOutlined />}
                onClick={onCancel}
              >
                取消
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
