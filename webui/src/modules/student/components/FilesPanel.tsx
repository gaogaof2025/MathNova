import { BookMarked, FileCode2, FileText, FileUp, FolderOpen, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { DragEvent, ChangeEvent } from "react";

import { api, learningDocumentContentUrl } from "@/platform/http/api";
import { DocumentCodeView } from "./DocumentCodeView";
import { MarkdownContent } from "./MarkdownContent";
import { OriginalDocumentPreview } from "./OriginalDocumentPreview";
import { importedFilesStorageKey, openImportedFiles, type ImportedFile } from "./importedFiles";
// 800k UTF-16 characters is a generous but bounded preview. The byte slice
// below must stay a little larger than the worst case (4 bytes per character)
// so a CJK-only 800k-character document does not get cut short accidentally.
const MAX_PREVIEW_CHARS = 800_000;
const MAX_PREVIEW_BYTES = 4 * 1024 * 1024;

const MARKDOWN_EXTENSIONS = new Set(["md", "markdown", "mdown", "mkd"]);
const IMPORT_EXTENSIONS = new Set(["pdf", ...MARKDOWN_EXTENSIONS]);
const ACCEPT_ATTRIBUTE = Array.from(IMPORT_EXTENSIONS, (extension) => "." + extension).join(",");

function extensionOf(name: string) {
  const normalized = name.toLowerCase();
  const index = normalized.lastIndexOf(".");
  return index >= 0 ? normalized.slice(index + 1) : "";
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
  return (bytes / 1024 / 1024).toFixed(1) + " MB";
}

function checkUpload(file: File) {
  if (file.name.lastIndexOf(".") < 1 || !IMPORT_EXTENSIONS.has(extensionOf(file.name))) {
    throw new Error("不支持的格式，仅支持 PDF 和 Markdown 文档");
  }
  if (!file.size) throw new Error("文件为空");
  if (file.size > 64 * 1024 * 1024) throw new Error("单个文件不能超过 64 MiB");
}

function StoredPreview({ file, workspaceId }: { file: ImportedFile; workspaceId: string }) {
  const [text, setText] = useState<string>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (file.language !== "markdown") return;
    const controller = new AbortController();
    void api.previewLearningMarkdown(workspaceId, file.id, MAX_PREVIEW_BYTES, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setText(result); })
      .catch(() => { if (!controller.signal.aborted) setError("文档预览加载失败"); });
    return () => controller.abort();
  }, [workspaceId, file.id, file.language, attempt]);
  if (file.language === "pdf") {
    const url = learningDocumentContentUrl(workspaceId, file.id);
    return <div className="files-panel-original">
      <iframe title={file.name + " 原件预览"} src={url + "#navpanes=0&view=FitH"} />
      <a href={url} target="_blank" rel="noopener noreferrer">在新标签页打开 PDF</a>
    </div>;
  }
  if (error) return <div role="alert">{error} <button type="button" onClick={() => { setError(""); setAttempt((v) => v + 1); }}>重试</button></div>;
  if (text === undefined) return <div role="status">正在打开文档……</div>;
  return <>
    {(file.bytes > MAX_PREVIEW_BYTES || text.length > MAX_PREVIEW_CHARS) && <small>仅预览前段，完整原件已保存。</small>}
    <MarkdownContent>{text.slice(0, MAX_PREVIEW_CHARS)}</MarkdownContent>
  </>;
}

function LearningImportPanel({ storageKey, workspaceId }: {
  storageKey: string;
  workspaceId: string;
}) {
  const [collection] = useState(() => openImportedFiles(storageKey, workspaceId));
  const files = useSyncExternalStore(collection.subscribe, collection.snapshot);
  const processing = files.some(({ processing: progress }) =>
    progress && !progress.retrieval_ready && progress.status !== "failed" &&
    progress.embedding_status !== "failed" && (progress.status !== "ready" || Boolean(progress.embedding_status)));
  const [selectedId, setSelectedId] = useState<string | null>(files[files.length - 1]?.id ?? null);
  const [dragging, setDragging] = useState(false);
  const [pendingBatches, setPendingBatches] = useState(0);
  const [error, setError] = useState("");
  const [clearing, setClearing] = useState(false);
  const [listError, setListError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);
  const selected = files.find((file) => file.id === selectedId) ?? files.at(-1) ?? null;

  useEffect(() => {
    collection.migrate();
    void collection.restoreDocuments().catch(() => setError("无法打开浏览器保存的文档，请检查浏览器存储权限。"));
    void collection.refresh().catch((err: Error) => setListError(err.message || "文件列表加载失败"));
  }, [collection]);

  useEffect(() => {
    if (!processing) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try { await collection.refresh(); if (active) setListError(""); }
      catch (reason) { if (active) setListError((reason as Error).message); }
      if (active) timer = setTimeout(poll, 4000);
    };
    timer = setTimeout(poll, 4000);
    return () => { active = false; clearTimeout(timer); };
  }, [collection, processing]);


  const importFiles = async (incoming: FileList | File[], migrating?: ImportedFile) => {
    if (clearing) return;
    setError("");
    const list = Array.from(incoming);
    if (!list.length) return;
    const problems: string[] = [];
    const generation = collection.beginRead();
    setPendingBatches((count) => count + 1);
    try {
      for (const file of list) {
        if (!collection.isCurrentRead(generation)) break;
        try {
          checkUpload(file);
          const id = await collection.upload(file, generation);
          if (id) {
            setSelectedId(id);
            if (migrating) await collection.remove(migrating);
          }
        } catch (reason) {
          const message = reason instanceof Error && reason.name === "QuotaExceededError" ? "浏览器存储空间不足"
            : reason instanceof Error ? reason.message : "无法读取";
          problems.push(file.name + "：" + message);
        }
      }
    } finally {
      collection.endRead();
      setPendingBatches((count) => count - 1);
    }
    if (problems.length && collection.isCurrentRead(generation)) setError(problems.join("；"));
  };

  const removeFile = async (file: ImportedFile) => {
    setError("");
    try {
      await collection.remove(file);
      if (selectedId === file.id) setSelectedId(collection.snapshot().at(-1)?.id ?? null);
    } catch (err) { setError(`删除 ${file.name} 失败，${err instanceof Error ? err.message : "请重试"}`); }
  };
  const clearAll = async () => {
    setClearing(true);
    try {
      await collection.clear();
      setSelectedId(null);
      setError("");
      setListError("");
    } catch (err) {
      setError(`清空文件失败，${err instanceof Error ? err.message : "请重试"}`);
      // An in-flight upload may have succeeded before the failed bulk deletion.
      await collection.refresh().catch((reason: Error) => setListError(reason.message));
    }
    finally { setClearing(false); }
  };

  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    dragDepth.current = 0;
    setDragging(false);
    void importFiles(event.dataTransfer.files);
  };
  const onInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    void importFiles(event.target.files ?? []);
    event.target.value = "";
  };

  const selectLocalFile = (id: string) => {
    setSelectedId(id);
  };

  const selectedLanguage = selected?.language === "code" ? selected.codeLanguage : selected?.language ?? "text";
  const sortedFiles = useMemo(() => [...files].sort((a, b) => b.importedAt - a.importedAt), [files]);


  return (
    <section
      className={["files-panel", dragging && "dragging"].filter(Boolean).join(" ")}
      aria-label="文件工具"
      onDragEnter={(event) => { event.preventDefault(); dragDepth.current += 1; setDragging(true); }}
      onDragOver={(event) => { event.preventDefault(); }}
      onDragLeave={(event) => { event.preventDefault(); dragDepth.current = Math.max(0, dragDepth.current - 1); if (dragDepth.current === 0) setDragging(false); }}
      onDragEnd={() => { dragDepth.current = 0; setDragging(false); }}
      onDrop={onDrop}
    >
      <header className="files-panel-toolbar">
        <div><FolderOpen size={17} /><strong>学习文档导入</strong>
          {pendingBatches ? <small role="status">正在保存文档……</small> : <small>PDF / Markdown</small>}
        </div>
        <div className="files-panel-actions">
          <button type="button" disabled={clearing} onClick={() => inputRef.current?.click()}><FileUp size={15} />导入</button>
          {(files.length > 0 || pendingBatches > 0 || clearing) && <button type="button" className="danger" disabled={clearing} onClick={clearAll}><Trash2 size={15} />清空</button>}
        </div>
        <input ref={inputRef} type="file" multiple accept={ACCEPT_ATTRIBUTE} aria-label="选择本地文件" onChange={onInputChange} />
      </header>

      {error && <div className="files-panel-error" role="alert">{error}<button type="button" aria-label="关闭提示" onClick={() => setError("")}><X size={14} /></button></div>}
      {listError && <div className="files-panel-error" role="alert">无法读取已保存的文档，{listError} <button type="button" onClick={() => void collection.refresh().then(() => setListError("")).catch((err: Error) => setListError(err.message))}>重试</button></div>}
      {collection.storageFull && <div className="files-panel-error" role="alert">浏览器存储空间不足，刷新后可能无法保留文件列表的最新更改。</div>}

      {sortedFiles.length === 0 ? (
        <button className="files-panel-dropzone" type="button" onClick={() => inputRef.current?.click()}>
          <span><FileUp size={22} /></span>
          <strong>导入学习文档</strong>
          <p>点击选择或拖入 PDF、Markdown 文档。</p>
        </button>
      ) : (
        <>
          {sortedFiles.length > 0 && <ul className="files-panel-list" aria-label="已导入文件">
            {sortedFiles.map((file) => {
              const Icon = file.language === "markdown" ? BookMarked : file.language === "code" ? FileCode2 : FileText;
              const active = file.id === (selected?.id ?? sortedFiles[0].id);
              const progress = file.processing;
              const detail = file.stored ? (progress?.retrieval_ready ? "已处理完毕" : "处理中") : "";
              const canRetry = progress?.status === "failed" ||
                (progress?.status === "ready" && progress.embedding_status === "failed");
              return (
                <li className={["files-panel-file", active && "active"].filter(Boolean).join(" ")} key={file.id}>
                  <button type="button" aria-label={"预览 " + file.name} aria-current={active ? "true" : undefined} onClick={() => selectLocalFile(file.id)}><Icon size={15} /><span><strong>{file.name}</strong><small>{formatBytes(file.bytes)}{file.stored ? "" : " · 仅保存在此浏览器"}{file.truncated ? " · 仅预览前段" : ""}{detail && " · " + detail}</small></span></button>
                  {canRetry && (
                    <button type="button" aria-label={"重试 " + file.name} onClick={() => {
                      setError("");
                      void collection.retry(file).catch(() => setError("重试失败，请稍后再试。"));
                    }}>重试</button>
                  )}
                  <button type="button" className="files-panel-remove" aria-label={"移除 " + file.name} onClick={() => void removeFile(file)}><X size={14} /></button>
                </li>
              );
            })}
          </ul>}

          {selected && <div className="files-panel-preview">
            <div className="files-panel-preview-header"><span>{selected.language === "markdown" ? <BookMarked size={15} /> : selected.language === "code" ? <FileCode2 size={15} /> : <FileText size={15} />}</span><strong>{selected.name}</strong>{selected && <small>{selected.language === "code" && selected.codeLanguage ? selected.codeLanguage : selected.language}</small>}</div>
            <div className="files-panel-preview-body">
              {!selected.stored && selected.language === "pdf" && selected.source && <button type="button" disabled={clearing || pendingBatches > 0} onClick={() => void importFiles([new File([selected.source!], selected.name, { type: "application/pdf" })], selected)}>将原件保存到账号</button>}
              {!selected.stored && selected.language === "markdown" && <small>重新导入 Markdown 原件即可保存到账号。</small>}
              {selected.stored ? <StoredPreview key={selected.id} file={selected} workspaceId={workspaceId} />
                : selected.source ? <OriginalDocumentPreview key={selected.id} file={selected} />
                : selected.language === "markdown" ? <MarkdownContent>{selected.content}</MarkdownContent>
                : selected.language === "code" ? <DocumentCodeView language={selectedLanguage} code={selected.content} />
                  : <pre className="files-panel-plain">{selected.content}</pre>}
            </div>
          </div>}
        </>
      )}
    </section>
  );
}

export function FilesPanel({ userId, workspaceId }: {
  userId?: string | null;
  workspaceId?: string;
}) {
  const key = importedFilesStorageKey(userId ?? null, workspaceId ?? "default");
  return <LearningImportPanel key={key} storageKey={key} workspaceId={workspaceId ?? "default"} />;
}
