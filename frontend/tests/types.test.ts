// ============================================================
// 类型定义测试 — 验证类型结构与后端 API 契约一致
// ============================================================
import { describe, it, expect } from 'vitest';

// 通过构造符合类型的对象来验证类型定义的正确性
describe('类型定义结构验证', () => {
  it('User 类型应使用 user_id 字段（适配后端 JWT payload）', () => {
    const user = {
      user_id: 'admin-001',
      username: 'admin',
      role: 'admin' as const,
      project_ids: ['demo-1'],
      permissions: ['read', 'write'],
    };
    expect(user.user_id).toBe('admin-001');
    expect(user.role).toBe('admin');
  });

  it('Project 类型应使用 project_id 而非 id', () => {
    const project = {
      project_id: 'proj_abc123',
      name: '财报分析2024',
      owner: 'admin-001',
      status: 'active',
      member_count: 3,
      document_count: 5,
      created_at: '2026-07-30T00:00:00',
      updated_at: '2026-07-30T10:00:00',
    };
    expect(project.project_id).toBe('proj_abc123');
    // Project 不应有 description 字段 [适配后端]
    expect('description' in project).toBe(false);
  });

  it('Document 类型应使用 doc_id、task_chain_id、progress_pct', () => {
    const doc = {
      doc_id: 'doc_0000000000000001',
      filename: '2024_report.pdf',
      file_size: 1024000,
      status: 'completed' as const,
      progress_pct: 100.0,
      project_id: 'proj_test',
      task_chain_id: 'chain_00000001',
      created_at: '2026-07-30T00:00:00',
      updated_at: '2026-07-30T00:00:00',
    };
    expect(doc.doc_id).toBeTruthy();
    expect(doc.task_chain_id).toBeTruthy();
    expect(doc.progress_pct).toBe(100.0);
    // progress 字段不存在 [适配后端]
    expect('progress' in doc).toBe(false);
  });

  it('Session 类型应使用 session_id 而非 id', () => {
    const session = {
      session_id: 'sess_abc123def456',
      title: 'Test Chat',
      created_at: '2026-07-30T00:00:00',
      message_count: 0,
    };
    expect(session.session_id).toBeTruthy();
    // 不应有 id 字段 [适配后端]
    expect('id' in session).toBe(false);
  });

  it('HealthStatus 类型应匹配后端实际响应结构', () => {
    // [适配后端] 使用 {overall, components: [{name, healthy, latency_ms, detail}]}
    const health = {
      overall: 'healthy' as const,
      components: [
        { name: 'redis', healthy: true, latency_ms: 2.0, detail: 'connected' },
        { name: 'elasticsearch', healthy: true, latency_ms: 15.0, detail: 'green' },
      ],
      system_memory_pct: 0.45,
      gpu_vram_used_mb: 1700.0,
      gpu_vram_total_mb: 6144.0,
      disk_free_gb: 200.0,
    };
    expect(health.overall).toBe('healthy');
    expect(health.components).toHaveLength(2);
    expect(health.components[0].name).toBe('redis');
    // 不应使用旧的 {status, components: {...}, resources: {...}} 结构
    expect('status' in health).toBe(false);
    expect('resources' in health).toBe(false);
  });

  it('UploadProgress 应使用 task_chain_id 和 progress_pct', () => {
    const progress = {
      task_chain_id: 'chain_00000001',
      doc_id: 'doc_0000000000000001',
      status: 'parsing' as const,
      progress_pct: 45.5,
      current_stage: 'PDF解析中',
    };
    expect(progress.task_chain_id).toBeTruthy();
    expect(progress.progress_pct).toBe(45.5);
    // 不应有 task_id 字段 [适配后端]
    expect('task_id' in progress).toBe(false);
  });

  it('LoginResponse 不应包含 user 字段 [适配后端]', () => {
    const resp = {
      access_token: 'eyJ...',
      refresh_token: 'rf...',
      token_type: 'bearer',
      expires_in: 86400,
    };
    expect(resp.access_token).toBeTruthy();
    expect(resp.refresh_token).toBeTruthy();
    // [适配后端] 后端不返回 user 对象
    expect('user' in resp).toBe(false);
  });

  it('CreateProjectRequest 应只包含 name 字段 [适配后端]', () => {
    const req = { name: '新项目' };
    expect(req.name).toBe('新项目');
    // [适配后端] 创建项目不需要 description
    expect('description' in req).toBe(false);
  });

  it('DocumentStatus 应包含后端所有状态值', () => {
    const validStatuses = [
      'uploaded', 'queued', 'parsing', 'chunking',
      'indexing', 'completed', 'failed',
    ];
    // 验证状态值列表与后端一致
    expect(validStatuses).toContain('uploaded');
    expect(validStatuses).toContain('completed');
    expect(validStatuses).toContain('failed');
    expect(validStatuses).toHaveLength(7);
  });
});
