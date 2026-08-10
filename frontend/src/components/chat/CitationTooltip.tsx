// ============================================================
// 引用 Tooltip 组件
// [后端就绪后启用] citation 数据由后端 SSE 推送
// ============================================================

import { Tooltip, Button } from 'antd';
import { FileTextOutlined } from '@ant-design/icons';
import type { ReactNode } from 'react';
import type { Citation } from '../../types';

interface CitationTooltipProps {
  citation: Citation;
  children: ReactNode;
  onViewOriginal?: (docId: string, page: number) => void;
}

export default function CitationTooltip({
  citation,
  children,
  onViewOriginal,
}: CitationTooltipProps) {
  const tooltipContent = (
    <div className="max-w-xs">
      <div className="font-medium text-sm mb-1">{citation.doc_title || '文档'}</div>
      <div className="text-xs text-gray-400 mb-1">第 {citation.page_num} 页</div>
      {citation.snippet && (
        <div className="text-xs text-gray-500 mb-2 italic border-l-2 border-gray-300 pl-2">
          "{citation.snippet}"
        </div>
      )}
      {onViewOriginal && (
        <Button
          type="link"
          size="small"
          className="p-0"
          icon={<FileTextOutlined />}
          onClick={() => onViewOriginal(citation.doc_id, citation.page_num)}
        >
          查看原文
        </Button>
      )}
    </div>
  );

  return (
    <Tooltip title={tooltipContent} placement="top">
      <span className="cursor-pointer">{children}</span>
    </Tooltip>
  );
}
