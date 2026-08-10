// ============================================================
// 文档状态管理 (documentStore)
// [适配后端] 使用 doc_id, task_chain_id, progress_pct
// ============================================================

import { create } from 'zustand';
import { documentApi } from '../services/documentApi';
import type { Document, UploadProgress } from '../types';
import { message } from 'antd';

interface DocumentState {
  documents: Document[];
  total: number;
  loading: boolean;
  error: string | null;
  uploadProgress: Map<string, UploadProgress>; // task_chain_id -> UploadProgress

  // 方法
  fetchDocuments: (projectId: string, params?: { page?: number; page_size?: number; status?: string }) => Promise<void>;
  uploadDocument: (file: File, projectId: string) => Promise<void>;
  deleteDocument: (docId: string) => Promise<void>;
  updateProgress: (taskChainId: string, progress: UploadProgress) => void;
}

export const useDocumentStore = create<DocumentState>((set) => ({
  documents: [],
  total: 0,
  loading: false,
  error: null,
  uploadProgress: new Map(),

  // 获取文档列表
  fetchDocuments: async (projectId, params) => {
    set({ loading: true, error: null });
    try {
      const response = await documentApi.getDocuments(projectId, params);
      set({
        documents: response.items,
        total: response.total,
        loading: false,
      });
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '获取文档列表失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 上传文档
  uploadDocument: async (file, projectId) => {
    set({ loading: true, error: null });
    try {
      // [适配后端] 响应字段：doc_id, task_chain_id
      const response = await documentApi.uploadDocument(file, projectId);
      const { doc_id, task_chain_id } = response;

      const now = new Date().toISOString();

      // 初始化进度记录
      const initialProgress: UploadProgress = {
        task_chain_id,
        doc_id,
        status: 'uploaded',
        progress_pct: 0,
        current_stage: '等待解析',
        message: '文档已上传，等待处理',
      };

      // 构建新文档对象并加入列表 + 更新进度
      const newDocument: Document = {
        doc_id,
        filename: file.name,
        file_size: file.size,
        status: 'uploaded',
        progress_pct: 0,
        project_id: projectId,
        task_chain_id,
        created_at: now,
        updated_at: now,
      };

      set((state) => {
        const newMap = new Map(state.uploadProgress);
        newMap.set(task_chain_id, initialProgress);
        return {
          documents: [newDocument, ...state.documents],
          uploadProgress: newMap,
          loading: false,
        };
      });

      message.success('文档上传成功，开始解析');
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '上传失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 删除文档
  deleteDocument: async (docId) => {
    set({ loading: true, error: null });
    try {
      await documentApi.deleteDocument(docId);
      // [适配后端] 使用 doc_id 匹配
      set((state) => ({
        documents: state.documents.filter(d => d.doc_id !== docId),
        loading: false,
      }));
      message.success('文档删除成功');
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : '删除失败';
      set({ loading: false, error: errorMessage });
      message.error(errorMessage);
    }
  },

  // 更新解析进度（由 WebSocket 调用）
  // [适配后端] 使用 task_chain_id 和 progress_pct
  updateProgress: (taskChainId, progress) => {
    set((state) => {
      // 1. 更新进度 Map
      const newMap = new Map(state.uploadProgress);
      newMap.set(taskChainId, progress);

      // 2. 同步更新文档列表中的状态
      const updatedDocuments = state.documents.map(doc => {
        if (doc.doc_id === progress.doc_id) {
          return {
            ...doc,
            status: progress.status,
            progress_pct: progress.progress_pct,
          };
        }
        return doc;
      });

      return {
        uploadProgress: newMap,
        documents: updatedDocuments,
      };
    });
  },
}));
