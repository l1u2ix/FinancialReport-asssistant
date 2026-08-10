// ============================================================
// 对话面板容器
// ============================================================

import { useEffect, useRef, useState } from 'react';
import { Empty, Modal } from 'antd';
import { useChatStore } from '../../stores/chatStore';
import { chatApi } from '../../services/chatApi';
import MessageBubble from './MessageBubble';
import StreamingAnswer from './StreamingAnswer';
import QuestionInput from './QuestionInput';
import PDFViewer from './PDFViewer';
import type { Citation } from '../../types';

interface ChatPanelProps {
  sessionId: string;
  projectId: string;
}

export default function ChatPanel({ sessionId, projectId }: ChatPanelProps) {
  const { messages, isStreaming, streamingContent, setMessages, sendMessage } =
    useChatStore();
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // 引用原文预览：记录待查看的 PDF（doc_id + 页码）
  const [pdfPreview, setPdfPreview] = useState<{ docId: string; page: number } | null>(null);

  // 切换会话时加载消息历史
  useEffect(() => {
    if (sessionId) {
      chatApi.getMessages(sessionId).then((res) => {
        const msgs = (res.messages || []).map((m, i) => ({
          id: `msg_${i}`,
          session_id: sessionId,
          role: m.role,
          content: m.content,
          // [修复] 读取后端持久化的引用，而非硬编码空数组。
          // 此前切会话重拉历史后 citations 恒为空，上标引用点不开。
          citations: m.citations || [],
          created_at: m.timestamp || new Date().toISOString(),
        }));
        setMessages(msgs);
      });
    }
  }, [sessionId, setMessages]);

  // 自动滚动到底部
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, streamingContent]);

  const handleSend = (content: string) => {
    sendMessage(sessionId, content, projectId);
  };

  const handleCitationClick = (citation: Citation) => {
    // 引用查看原文 — 打开 PDF 预览，定位到引用页码
    if (citation.doc_id) {
      setPdfPreview({ docId: citation.doc_id, page: citation.page_num || 1 });
    }
  };

  if (!sessionId) {
    return <Empty description="请选择或创建一个会话" />;
  }

  return (
    <div className="flex flex-col h-full">
      {/* 消息区域 */}
      <div className="flex-1 overflow-auto p-4">
        {messages.map((msg) => (
          <MessageBubble
            key={msg.id}
            message={msg}
            onCitationClick={handleCitationClick}
          />
        ))}

        {/* 流式回答 */}
        {isStreaming && (
          <StreamingAnswer
            content={streamingContent}
            isStreaming={isStreaming}
          />
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* 输入区域 */}
      <QuestionInput
        onSend={handleSend}
        disabled={isStreaming}
        maxLength={2000}
        placeholder="输入问题，Enter 发送，Shift+Enter 换行..."
      />

      {/* 引用原文预览弹窗 */}
      <Modal
        open={!!pdfPreview}
        onCancel={() => setPdfPreview(null)}
        footer={null}
        width="80%"
        title="原文查看"
        destroyOnHidden
      >
        {pdfPreview && (
          <PDFViewer docId={pdfPreview.docId} initialPage={pdfPreview.page} />
        )}
      </Modal>
    </div>
  );
}
