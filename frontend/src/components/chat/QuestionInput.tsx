// ============================================================
// 问题输入框组件
// ============================================================

import { Input, Button, Space } from 'antd';
import { SendOutlined } from '@ant-design/icons';
import { useState } from 'react';

const { TextArea } = Input;

interface QuestionInputProps {
  onSend: (content: string) => void;
  disabled?: boolean;
  maxLength?: number;
  placeholder?: string;
}

export default function QuestionInput({
  onSend,
  disabled = false,
  maxLength = 2000,
  placeholder = '输入问题...',
}: QuestionInputProps) {
  const [value, setValue] = useState('');

  const handleSend = () => {
    const trimmed = value.trim();
    if (!trimmed || disabled) return;
    onSend(trimmed);
    setValue('');
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    // Enter 发送，Shift+Enter 换行
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const remaining = maxLength - value.length;

  return (
    <div className="border-t border-gray-200 p-4 bg-white">
      <Space direction="vertical" className="w-full" size="small">
        <TextArea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          disabled={disabled}
          maxLength={maxLength}
          autoSize={{ minRows: 2, maxRows: 5 }}
          className="border-none resize-none"
        />
        <div className="flex items-center justify-between">
          <span className={`text-xs ${remaining < 50 ? 'text-red-500' : 'text-gray-400'}`}>
            {remaining} 字
          </span>
          <Button
            type="primary"
            icon={<SendOutlined />}
            onClick={handleSend}
            disabled={disabled || !value.trim()}
            size="small"
          >
            发送
          </Button>
        </div>
      </Space>
    </div>
  );
}
