// ============================================================
// 对话分析页面（左侧会话列表 + 右侧对话区域）
// ============================================================

import { useEffect } from 'react';
import { useParams } from 'react-router-dom';
import { Typography } from 'antd';
import { useChatStore } from '../stores/chatStore';
import SessionList from '../components/chat/SessionList';
import ChatPanel from '../components/chat/ChatPanel';

const { Title } = Typography;

export default function ChatPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const {
    sessions,
    currentSession,
    fetchSessions,
    createSession,
    deleteSession,
    setCurrentSession,
  } = useChatStore();

  useEffect(() => {
    fetchSessions();
  }, [fetchSessions]);

  const handleCreateSession = async () => {
    await createSession();
  };

  const handleDeleteSession = async (sessionId: string) => {
    await deleteSession(sessionId);
  };

  return (
    <div className="h-full">
      <Title level={4} className="mb-4">对话分析</Title>

      <div className="flex border border-gray-200 rounded-lg overflow-hidden" style={{ height: 'calc(100vh - 200px)' }}>
        {/* 左侧会话列表 */}
        <div className="w-64 border-r border-gray-200 bg-white flex-shrink-0">
          <SessionList
            sessions={sessions}
            currentSessionId={currentSession?.session_id || null}
            onSelectSession={setCurrentSession}
            onCreateSession={handleCreateSession}
            onDeleteSession={handleDeleteSession}
          />
        </div>

        {/* 右侧对话区域 */}
        <div className="flex-1 flex flex-col bg-white">
          <ChatPanel
            sessionId={currentSession?.session_id || ''}
            projectId={projectId || ''}
          />
        </div>
      </div>
    </div>
  );
}
