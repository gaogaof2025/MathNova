import { api, type LearningDocument } from "@/platform/http/api";
import { deleteImportedDocuments, loadImportedDocuments } from "./importedDocumentStore";

const STORAGE_NAMESPACE = "nlp-agent.imported-files.v1";

export interface ImportedFile {
  id: string;
  name: string;
  content: string;
  language: "markdown" | "text" | "code" | "pdf" | "docx";
  source?: Blob;
  stored?: boolean;
  processing?: LearningDocument["processing"];
  codeLanguage: string;
  bytes: number;
  truncated: boolean;
  importedAt: number;
}

export function importedFilesStorageKey(userId: string | null, workspaceId: string) {
  const user = encodeURIComponent(userId?.trim() || "guest");
  const workspace = encodeURIComponent(workspaceId.trim() || "default");
  return STORAGE_NAMESPACE + ":" + user + ":" + workspace;
}

function legacySessionKeys(key: string): string[] {
  try {
    return Object.keys(localStorage).filter((entry) => entry.startsWith(key + ":"));
  } catch {
    return [];
  }
}

// A document can finish reading after the user has switched away and back.
// The mounted panel and pending readers for the workspace share a list.
const readingLists = new Map<string, ImportList>();

export function openImportedFiles(key: string, workspaceId: string) {
  return readingLists.get(key) ?? new ImportList(key, workspaceId);
}

function fromDocument(doc: LearningDocument): ImportedFile {
  return { id: doc.id, name: doc.name, language: doc.format, content: "", codeLanguage: "",
    importedAt: Date.parse(doc.created_at), bytes: doc.bytes, truncated: false, stored: true, processing: doc.processing };
}

class ImportList {
  private files: ImportedFile[];
  private legacyKeys: string[];
  private listeners = new Set<() => void>();
  private readers = 0;
  private purged = false;
  private documentsLoaded?: Promise<void>;
  private clearing?: Promise<void>;
  private uploads = new Set<Promise<LearningDocument>>();
  private removedIds = new Set<string>();
  private revision = 0;
  private generation = 0;
  storageFull = false;

  constructor(private key: string, private workspaceId: string) {
    this.legacyKeys = legacySessionKeys(key);
    const unique = new Map<string, ImportedFile>();
    for (const storageKey of [key, ...this.legacyKeys]) {
      for (const file of loadImportedFiles(storageKey)) {
        if (!unique.has(file.id)) unique.set(file.id, file);
      }
    }
    this.files = [...unique.values()].sort((a, b) => a.importedAt - b.importedAt);
  }

  async refresh() {
    // A list request started before a mutation must not undo the mutation in the UI.
    while (!this.purged) {
      const revision = this.revision;
      const { items } = await api.listLearningDocuments(this.workspaceId);
      if (this.purged) return;
      if (revision !== this.revision) continue;
      this.files = [...this.files.filter((file) => !file.stored), ...items.map(fromDocument)]
        .sort((left, right) => left.importedAt - right.importedAt);
      this.notify();
      return;
    }
  }

  snapshot = () => this.files;
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    readingLists.set(this.key, this);
    return () => { this.listeners.delete(listener); this.release(); };
  };

  beginRead() {
    this.readers++;
    readingLists.set(this.key, this);
    return this.generation;
  }

  isCurrentRead(generation: number) {
    return !this.purged && generation === this.generation;
  }

  private release() {
    if (!this.readers && !this.listeners.size && readingLists.get(this.key) === this) readingLists.delete(this.key);
  }

  endRead() {
    this.readers--;
    this.release();
  }

  restoreDocuments() {
    if (typeof indexedDB === "undefined") return Promise.resolve();
    return this.documentsLoaded ??= loadImportedDocuments(this.key).then((documents) => {
      if (!this.purged && documents.length) {
        this.files = [...this.files, ...documents].sort((a, b) => a.importedAt - b.importedAt);
        this.notify();
      }
    }).catch((error: unknown) => { this.documentsLoaded = undefined; throw error; });
  }

  async upload(file: File, generation: number) {
    if (!this.isCurrentRead(generation)) return;
    if (this.clearing) throw new Error("正在清空文档，请稍后导入");
    const pending = api.uploadLearningDocument(this.workspaceId, file);
    this.uploads.add(pending);
    let doc: LearningDocument;
    try { doc = await pending; }
    finally { this.uploads.delete(pending); }
    const deadline = Date.now() + 60_000;
    while (doc.status === "uploading" && this.isCurrentRead(generation)) {
      if (Date.now() > deadline) throw new Error("仍在后台保存，请稍后刷新文件列表");
      await new Promise((resolve) => setTimeout(resolve, 1000));
      if (!this.isCurrentRead(generation)) return;
      doc = await api.getLearningDocument(this.workspaceId, doc.id);
    }
    if (!this.isCurrentRead(generation)) return;
    if (this.removedIds.has(doc.id)) return;
    if (doc.status !== "stored") throw new Error("保存失败，请重新导入原件");
    this.revision++;
    this.files = [...this.files.filter((item) => !item.stored || item.id !== doc.id), fromDocument(doc)];
    this.notify();
    return doc.id;
  }

  async remove(file: ImportedFile) {
    this.beginRead();
    try {
      if (file.stored) {
        await api.deleteLearningDocument(this.workspaceId, file.id);
        this.removedIds.add(file.id);
        this.revision++;
        this.files = this.files.filter((item) => !item.stored || item.id !== file.id);
        this.notify();
      } else {
        if (file.source) await deleteImportedDocuments(this.key, file.id);
        this.replace(this.files.filter((item) => item !== file));
      }
    } finally { this.endRead(); }
  }

  async retry(file: ImportedFile) {
    const generation = this.generation;
    this.beginRead();
    try {
      const doc = await api.retryLearningDocument(this.workspaceId, file.id);
      if (!this.isCurrentRead(generation) || this.removedIds.has(doc.id)) return;
      this.revision++;
      this.files = this.files.map((item) => item.id === doc.id && item.stored ? fromDocument(doc) : item);
      this.notify();
    } finally { this.endRead(); }
  }

  clear() {
    ++this.generation;
    if (this.clearing) return this.clearing;
    this.beginRead();
    this.clearing = this.clearStoredFiles().finally(() => {
      this.clearing = undefined;
      this.endRead();
    });
    return this.clearing;
  }

  private async clearStoredFiles() {
    await Promise.allSettled([...this.uploads]);
    if (this.purged) return;
    await api.clearLearningDocuments(this.workspaceId);
    this.revision++;
    this.files = this.files.filter((item) => !item.stored);
    this.notify();
    if (typeof indexedDB !== "undefined") {
      await this.restoreDocuments();
      await deleteImportedDocuments(this.key);
    }
    this.replace([]);
    await this.refresh();
  }

  migrate() {
    if (this.legacyKeys.length) this.replace([...this.files]);
  }

  private replace(files: ImportedFile[]) {
    if (this.purged) return;
    this.files = files;
    try {
      localStorage.setItem(this.key, JSON.stringify(files.filter((file) => !file.source && !file.stored)));
      this.legacyKeys.forEach((key) => localStorage.removeItem(key));
      this.legacyKeys = [];
      this.storageFull = false;
    } catch {
      this.storageFull = true;
    }
    this.notify();
  }

  private notify() { this.listeners.forEach((listener) => listener()); }

  purge() {
    this.purged = true;
    this.files = [];
    this.notify();
  }
}

function loadImportedFiles(key: string): ImportedFile[] {
  try {
    const raw = JSON.parse(localStorage.getItem(key) ?? "[]") as ImportedFile[];
    return Array.isArray(raw) ? raw.filter((item) => item && typeof item.id === "string" && typeof item.name === "string" && typeof item.content === "string") : [];
  } catch {
    return [];
  }
}

/**
 * Removes the current user/workspace file cache. Privacy-sensitive local notes
 * should not survive a logout even when another account logs in on the same
 * browser. The per-key isolation still prevents cross-account reads, but
 * deleting the key on logout avoids leaving dormant copies behind.
 */
export async function clearImportedFiles(userId: string | null, workspaceId: string) {
  const storageKey = importedFilesStorageKey(userId, workspaceId);
  const matches = (key: string) => key === storageKey || key.startsWith(storageKey + ":");
  for (const [key, list] of readingLists) {
    if (matches(key)) {
      list.purge();
      readingLists.delete(key);
    }
  }
  try {
    Object.keys(localStorage).filter(matches).forEach((key) => localStorage.removeItem(key));
  } catch {
    // Storage can be unavailable in private browsing; removal is best-effort.
  }
  if (typeof indexedDB !== "undefined") await deleteImportedDocuments(storageKey);
}
