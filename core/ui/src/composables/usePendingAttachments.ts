import { computed, ref, watch } from 'vue';
import type { CoreAttachment, CoreAttachmentInputItem } from '@/types.ts';

// user:“输入信息包含文本草稿+待发附件，按会话保存且重启恢复”
// +(托盘是独立的未发送列表，不是草稿文本的一部分；按 thread 存 localStorage，
// 只恢复已上传成功的项，上传中/失败的不跨重启保留)。
export const CORE_COMPOSER_ATTACHMENTS_PREFIX = 'lamtools-core.composer.attachments.';

function attachmentsStorageKey(sessionId: string): string {
  return `${CORE_COMPOSER_ATTACHMENTS_PREFIX}${sessionId}`;
}

function storageOrNull(): Storage | null {
  try {
    return typeof window !== 'undefined' && window.localStorage ? window.localStorage : null;
  } catch {
    return null;
  }
}

function readStoredAttachments(sessionId: string): CoreAttachment[] {
  const storage = storageOrNull();
  if (!storage || !sessionId) return [];
  try {
    const raw = storage.getItem(attachmentsStorageKey(sessionId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is CoreAttachment =>
        Boolean(item)
        && typeof item === 'object'
        && typeof (item as CoreAttachment).id === 'string'
        // Path references live in the draft text, not in the sendable tray;
        // restoring them here would make the tray/workbench mirror clear them.
        && !(item as CoreAttachment).id.startsWith('path:')
        && (item as CoreAttachment).status === 'uploaded')
      .map(item => ({ ...item, status: 'uploaded' as const }));
  } catch {
    return [];
  }
}

function writeStoredAttachments(sessionId: string, items: CoreAttachment[]): void {
  const storage = storageOrNull();
  if (!storage || !sessionId) return;
  try {
    const key = attachmentsStorageKey(sessionId);
    const uploaded = items.filter(item => item.status === 'uploaded' && item.id);
    if (uploaded.length === 0) storage.removeItem(key);
    else storage.setItem(key, JSON.stringify(uploaded));
  } catch {
    // Restricted storage must never break composing.
  }
}

export function usePendingAttachments() {
  const pendingAttachments = ref<CoreAttachment[]>([]);
  let currentSessionId = '';
  // The active tray and parked trays are owned here. Only confirmed uploaded
  // metadata is durable; in-flight/failed entries survive navigation, not restart.
  const parked = new Map<string, CoreAttachment[]>();
  let disposed = false;

  function sessionItems(sessionId: string): CoreAttachment[] {
    return sessionId === currentSessionId ? pendingAttachments.value : parked.get(sessionId) ?? readStoredAttachments(sessionId);
  }

  function replaceSessionItems(sessionId: string, items: CoreAttachment[]): void {
    if (disposed) return;
    if (sessionId === currentSessionId) pendingAttachments.value = items;
    else if (sessionId) {
      if (items.length) parked.set(sessionId, items);
      else parked.delete(sessionId);
      writeStoredAttachments(sessionId, items);
    }
  }

  function hasAttachment(id: string, sessionId = currentSessionId): boolean {
    return !disposed && sessionItems(sessionId).some(item => item.id === id);
  }

  /** Park the outgoing session's tray and restore the incoming one. */
  function setSession(sessionId: string | null | undefined): void {
    const nextId = String(sessionId || '');
    if (nextId === currentSessionId) return;
    if (currentSessionId) {
      if (pendingAttachments.value.length) parked.set(currentSessionId, pendingAttachments.value);
      else parked.delete(currentSessionId);
      writeStoredAttachments(currentSessionId, pendingAttachments.value);
    }
    currentSessionId = nextId;
    pendingAttachments.value = nextId ? parked.get(nextId) ?? readStoredAttachments(nextId) : [];
    parked.delete(nextId);
  }

  /** Persist the current tray (the watcher below calls this on every change). */
  function persistCurrent(): void {
    if (currentSessionId) writeStoredAttachments(currentSessionId, pendingAttachments.value);
  }

  watch(pendingAttachments, () => persistCurrent())

  const hasBlockingFailure = computed(() =>
    pendingAttachments.value.some(item => item.status === 'failed' || item.status === 'uploading'),
  );

  const attachmentInputItems = computed<CoreAttachmentInputItem[]>(() =>
    pendingAttachments.value
      .filter(item => item.status === 'uploaded' && !item.id.startsWith('path:'))
      .map(item => ({
        type: 'attachment',
        attachment_id: item.id,
        path: item.path,
        filename: item.filename,
        mime_type: item.mime_type,
        preview_type: item.preview_type,
        size: item.size,
      })),
  );

  // user:“添加附件，处理显示图标”+(处理状态立即进入输入框并阻止提前发送)。
  function addProcessing(id: string, filename: string, path: string) {
    pendingAttachments.value = [...pendingAttachments.value, { id, filename, path, mime_type: 'application/octet-stream', size: 0, preview_type: 'external', status: 'uploading' }]
  }
  function addUploaded(attachment: CoreAttachment, sessionId = currentSessionId) {
    const uploaded: CoreAttachment = { ...attachment, status: 'uploaded' };
    replaceSessionItems(sessionId, [
      ...sessionItems(sessionId).filter(item => item.id !== uploaded.id),
      uploaded,
    ]);
  }

  function markFailed(id: string, filename: string, error: string, sessionId = currentSessionId) {
    const failed: CoreAttachment = {
      id,
      filename,
      label: filename,
      mime_type: 'application/octet-stream',
      size: 0,
      preview_type: 'external',
      status: 'failed',
      error,
      path: sessionItems(sessionId).find(item => item.id === id)?.path,
    };
    replaceSessionItems(sessionId, [
      ...sessionItems(sessionId).filter(item => item.id !== id),
      failed,
    ]);
  }

  function removeAttachment(id: string, sessionId = currentSessionId) {
    replaceSessionItems(sessionId, sessionItems(sessionId).filter(item => item.id !== id));
  }

  function clearAttachments() {
    pendingAttachments.value = [];
  }

  function discardSession(sessionId: string): void {
    parked.delete(sessionId);
    if (sessionId === currentSessionId) {
      pendingAttachments.value = [];
      currentSessionId = '';
    }
    writeStoredAttachments(sessionId, []);
  }

  function dispose(): void {
    persistCurrent();
    disposed = true;
    parked.clear();
    currentSessionId = '';
    pendingAttachments.value = [];
  }

  // user:“做吧”+(迟到的发送结果只能移除原聊天里已提交的附件，保留新增文件)。
  function removeSubmittedAttachments(sessionId: string, submitted: import('@/types.ts').CoreInputItem[]): void {
    const ids = new Set(submitted.filter(item => item.type === 'attachment').map(item => item.attachment_id))
    if (!ids.size) return
    if (disposed) writeStoredAttachments(sessionId, readStoredAttachments(sessionId).filter(item => !ids.has(item.id)))
    else replaceSessionItems(sessionId, sessionItems(sessionId).filter(item => !ids.has(item.id)))
  }

  return {
    pendingAttachments,
    hasBlockingFailure,
    hasAttachment,
    attachmentInputItems,
    addUploaded,
    addProcessing,
    markFailed,
    removeAttachment,
    clearAttachments,
    discardSession,
    dispose,
    removeSubmittedAttachments,
    setSession,
    persistCurrent,
  };
}
