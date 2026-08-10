// ============================================================
// 消息气泡组件
// ============================================================

import { Avatar } from 'antd';
import { UserOutlined, RobotOutlined } from '@ant-design/icons';
import { useCallback } from 'react';
import type { Message, Citation } from '../../types';
import { renderMarkdown } from '../../utils/markdown';
import CitationTooltip from './CitationTooltip';
import { findCitationByIndex } from '../../utils/markdown';

interface MessageBubbleProps {
  message: Message;
  onCitationClick?: (citation: Citation) => void;
}

export default function MessageBubble({ message, onCitationClick }: MessageBubbleProps) {
  const isUser = message.role === 'user';

  // 将 Markdown 渲染为 HTML，并处理引用标记点击
  const html = renderMarkdown(message.content);

  // 处理引用点击事件
  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLDivElement>) => {
      const target = e.target as HTMLElement;
      if (target.classList.contains('citation-ref')) {
        const index = target.getAttribute('data-citation-index');
        if (index) {
          const citation = findCitationByIndex(message.citations, parseInt(index, 10));
          if (citation) {
            onCitationClick?.(citation);
          }
        }
      }
    },
    [message.citations, onCitationClick]
  );

  // 渲染引用标记为 CitationTooltip
  const renderContentWithCitations = () => {
    if (isUser || message.citations.length === 0) {
      return (
        <div
          className="markdown-body text-sm"
          dangerouslySetInnerHTML={{ __html: html }}
          onClick={handleClick}
        />
      );
    }

    // 对于 AI 回答，用 CitationTooltip 包裹引用标记
    // 首先用临时标记分割内容
    const parts: React.ReactNode[] = [];
    const regex = /(<sup class="citation-ref" data-citation-index="(\d+)">\[(\d+)\]<\/sup>)/g;
    let lastIndex = 0;
    let match: RegExpExecArray | null;

    while ((match = regex.exec(html)) !== null) {
      // 添加前面的文本
      if (match.index > lastIndex) {
        parts.push(
          <span
            key={`text-${lastIndex}`}
            dangerouslySetInnerHTML={{ __html: html.slice(lastIndex, match.index) }}
          />
        );
      }

      // 添加引用 Tooltip
      const index = parseInt(match[2], 10);
      const citation = message.citations.find(c => c.index === index);

      parts.push(
        <CitationTooltip
          key={`citation-${index}-${match.index}`}
          citation={citation || { index, doc_id: '', doc_title: '', page_num: 0, snippet: '' }}
          onViewOriginal={(docId, page) => onCitationClick?.({ index, doc_id: docId, doc_title: '', page_num: page, snippet: '' })}
        >
          <sup
            className="citation-ref cursor-pointer text-blue-600 hover:text-blue-800"
            data-citation-index={index}
          >
            [{index}]
          </sup>
        </CitationTooltip>
      );

      lastIndex = match.index + match[1].length;
    }

    // 添加剩余文本
    if (lastIndex < html.length) {
      parts.push(
        <span
          key={`text-${lastIndex}`}
          dangerouslySetInnerHTML={{ __html: html.slice(lastIndex) }}
        />
      );
    }

    return (
      <div className="markdown-body text-sm" onClick={handleClick}>
        {parts.length > 0 ? parts : (
          <span dangerouslySetInnerHTML={{ __html: html }} />
        )}
      </div>
    );
  };

  return (
    <div className={`flex gap-3 mb-4 ${isUser ? 'flex-row-reverse' : ''}`}>
      {/* 头像 */}
      <Avatar
        icon={isUser ? <UserOutlined /> : <RobotOutlined />}
        className={isUser ? 'bg-blue-500' : 'bg-green-500'}
        size="small"
      />

      {/* 消息内容 */}
      <div
        className={`max-w-[70%] rounded-lg px-4 py-2 ${
          isUser
            ? 'bg-blue-500 text-white'
            : 'bg-gray-100 text-gray-800'
        }`}
      >
        {renderContentWithCitations()}
        <div className={`text-xs mt-1 ${isUser ? 'text-blue-100' : 'text-gray-400'}`}>
          {new Date(message.created_at).toLocaleTimeString('zh-CN', {
            hour: '2-digit',
            minute: '2-digit',
          })}
        </div>
      </div>
    </div>
  );
}
