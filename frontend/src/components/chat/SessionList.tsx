// ============================================================
// 会话列表组件
// ============================================================

import { List, Button, Popconfirm, Typography } from 'antd';
import { PlusOutlined, DeleteOutlined, MessageOutlined } from '@ant-design/icons';
import type { Session } from '../../types';

const { Text } = Typography;

interface SessionListProps {
  sessions: Session[];
  currentSessionId: string | null;
  onSelectSession: (session: Session) => void;
  onCreateSession: () => void;
  onDeleteSession: (sessionId: string) => void;
}

export default function SessionList({
  sessions,
  currentSessionId,
  onSelectSession,
  onCreateSession,
  onDeleteSession,
}: SessionListProps) {
  return (
    <div className="flex flex-col h-full">
      {/* 新建会话按钮 */}
      <div className="p-3">
        <Button
          type="primary"
          block
          icon={<PlusOutlined />}
          onClick={onCreateSession}
        >
          新建会话
        </Button>
      </div>

      {/* 会话列表 */}
      <div className="flex-1 overflow-auto">
        <List
          dataSource={sessions}
          renderItem={(session) => {
            const isActive = session.session_id === currentSessionId;
            return (
              <List.Item
                key={session.session_id}
                className={`cursor-pointer px-3 hover:bg-gray-50 ${
                  isActive ? 'bg-blue-50 border-l-2 border-blue-500' : ''
                }`}
                onClick={() => onSelectSession(session)}
                actions={[
                  <Popconfirm
                    key="delete"
                    title="确定删除此会话？"
                    onConfirm={(e) => {
                      e?.stopPropagation();
                      onDeleteSession(session.session_id);
                    }}
                    okText="删除"
                    cancelText="取消"
                  >
                    <Button
                      type="text"
                      size="small"
                      danger
                      icon={<DeleteOutlined />}
                      onClick={(e) => e.stopPropagation()}
                    />
                  </Popconfirm>,
                ]}
              >
                <List.Item.Meta
                  avatar={<MessageOutlined className="text-gray-400" />}
                  title={
                    <Text ellipsis className="text-sm">
                      {session.title || '新对话'}
                    </Text>
                  }
                  description={
                    <Text className="text-xs text-gray-400">
                      {new Date(session.created_at).toLocaleDateString('zh-CN')}
                      {session.message_count > 0 && ` · ${session.message_count} 条消息`}
                    </Text>
                  }
                />
              </List.Item>
            );
          }}
          locale={{ emptyText: '暂无会话' }}
        />
      </div>
    </div>
  );
}
