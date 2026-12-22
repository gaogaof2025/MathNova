import { useEffect, useRef, useState } from "react";

import type { ImportedFile } from "./importedFiles";

const WORD_FRAME = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'">
<style>html,body{margin:0}body{background:#eee}#pages .docx-wrapper{padding:6px;align-items:flex-start}#pages .docx-wrapper>section{margin:0 auto 8px}</style>
</head><body><main id="pages"></main></body></html>`;

function WordPreview({ source, name }: { source: Blob; name: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [page, setPage] = useState<Document | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    const element = frame.current;
    const container = page?.getElementById("pages");
    if (!container || !element || !page) return;
    let active = true;
    let observer: ResizeObserver | undefined;
    const render = async () => {
      const [{ renderAsync }, data] = await Promise.all([import("docx-preview"), source.arrayBuffer()]);
      if (!active) return;
      await renderAsync(data, container, undefined, {
        ignoreLastRenderedPageBreak: false,
        renderAltChunks: false,
        useBase64URL: true,
      });
      if (!active) return;
      // Keep the preview on the imported document when a worksheet contains links.
      container.querySelectorAll("a").forEach((link) => link.removeAttribute("href"));
      const pages = Array.from(container.querySelectorAll<HTMLElement>("section.docx"));
      if (!pages.length) throw new Error("缺少 Word 正文");
      const fitWidth = () => {
        const available = page.documentElement.clientWidth;
        const widest = Math.max(...pages.map((sheet) => sheet.offsetWidth));
        if (available && widest) container.style.zoom = String(Math.min(1, available / (widest + 14)));
      };
      fitWidth();
      observer = new ResizeObserver(fitWidth);
      observer.observe(element);
      setStatus("ready");
    };
    void render().catch(() => { if (active) setStatus("error"); });
    return () => { active = false; observer?.disconnect(); };
  }, [page, source]);

  return <div className="files-panel-original">
    {status === "loading" && <p role="status">正在打开 Word 文档……</p>}
    {status === "error" && <p role="alert">无法预览 {name}。请用 Word 或 WPS 打开，确认文件完整，并另存为未加密的 .docx 后重试。</p>}
    <iframe ref={frame} title={name + " 原件预览"} sandbox="allow-same-origin" srcDoc={WORD_FRAME}
      style={{ visibility: status === "ready" ? "visible" : "hidden" }}
      onLoad={() => setPage(frame.current?.contentDocument ?? null)} />
  </div>;
}

function PdfPreview({ source, name }: { source: Blob; name: string }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const link = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    const objectUrl = URL.createObjectURL(source);
    if (frame.current) frame.current.src = objectUrl + "#navpanes=0&view=FitH";
    if (link.current) link.current.href = objectUrl;
    return () => URL.revokeObjectURL(objectUrl);
  }, [source]);
  return <div className="files-panel-original">
    <iframe ref={frame} title={name + " 原件预览"} />
    <a ref={link} target="_blank" rel="noopener noreferrer">在新标签页打开 PDF</a>
  </div>;
}

export function OriginalDocumentPreview({ file }: { file: ImportedFile }) {
  if (!file.source) return null;
  return file.language === "pdf" ? <PdfPreview source={file.source} name={file.name} />
    : <WordPreview source={file.source} name={file.name} />;
}
