// ============================================================
// 文档 API
// [适配后端] 使用 doc_id，progress_pct，task_chain_id
// ============================================================

import api from './api';
import type {
  DocumentUploadResponse,
  DocumentListResponse,
  DocumentStatusResponse,
  DocumentDeleteResponse,
} from '../types/api';

/**
 * 获取文档列表
 */
export async function getDocuments(
  projectId: string,
  params?: { page?: number; page_size?: number; status?: string }
): Promise<DocumentListResponse> {
  const response = await api.get<DocumentListResponse>('/documents', {
    params: { project_id: projectId, ...params },
  });
  return response.data;
}

/**
 * 上传文档
 * [适配后端] project_id 作为查询参数传递
 */
export async function uploadDocument(
  file: File,
  projectId: string
): Promise<DocumentUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);

  const response = await api.post<DocumentUploadResponse>(
    `/documents/upload?project_id=${encodeURIComponent(projectId)}`,
    formData,
    { timeout: 100000000 }, // 上传大文件 + 后台派发需要更长时间
  );
  return response.data;
}

/**
 * 获取文档解析状态
 */
export async function getDocumentStatus(docId: string): Promise<DocumentStatusResponse> {
  const response = await api.get<DocumentStatusResponse>(`/documents/${docId}/status`);
  return response.data;
}

/**
 * 删除文档（软删除）
 */
export async function deleteDocument(docId: string): Promise<DocumentDeleteResponse> {
  const response = await api.delete<DocumentDeleteResponse>(`/documents/${docId}`);
  return response.data;
}

/**
 * 获取 PDF 文件（返回 URL，用于 pdfjs-dist 加载）
 * [适配后端] 需要通过 Authorization header 认证
 */
export function getDocumentFileUrl(docId: string): string {
  const baseUrl = import.meta.env.VITE_API_BASE_URL || '/api/v1';
  return `${baseUrl}/documents/${docId}/file`;
}

export const documentApi = { getDocuments, uploadDocument, getDocumentStatus, deleteDocument, getDocumentFileUrl };
