// ============================================================
// 项目卡片列表
// ============================================================

import { Card, Row, Col, Button, Empty } from 'antd';
import {
  FolderOutlined,
  FileTextOutlined,
  MessageOutlined,
  PlusOutlined,
} from '@ant-design/icons';
import type { Project } from '../../types';

interface ProjectListProps {
  projects: Project[];
  onCreateProject: () => void;
  onEnterProject: (projectId: string) => void;
}

export default function ProjectList({
  projects,
  onCreateProject,
  onEnterProject,
}: ProjectListProps) {
  return (
    <Card
      title="我的项目"
      extra={
        <Button type="primary" icon={<PlusOutlined />} onClick={onCreateProject}>
          新建项目
        </Button>
      }
      className="mb-4"
    >
      {projects.length === 0 ? (
        <Empty description="暂无项目，点击上方按钮新建" />
      ) : (
        <Row gutter={[16, 16]}>
          {projects.map((project) => (
            <Col key={project.project_id} xs={24} sm={12} md={8} lg={6}>
              <Card
                hoverable
                className="h-full"
                onClick={() => onEnterProject(project.project_id)}
              >
                <div className="flex items-start gap-3">
                  <FolderOutlined className="text-3xl text-blue-500 mt-1" />
                  <div className="flex-1 min-w-0">
                    <h3 className="text-base font-medium truncate mb-2">
                      {project.name}
                    </h3>
                    <div className="text-gray-500 text-xs space-y-1">
                      <div className="flex items-center gap-1">
                        <FileTextOutlined />
                        <span>{project.document_count} 份文档</span>
                      </div>
                      <div className="flex items-center gap-1">
                        <MessageOutlined />
                        <span>{project.member_count} 个成员</span>
                      </div>
                    </div>
                  </div>
                </div>
                <Button type="link" className="mt-3 p-0">
                  进入项目 →
                </Button>
              </Card>
            </Col>
          ))}
        </Row>
      )}
    </Card>
  );
}
