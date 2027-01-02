"use client";

import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { ApiError, api } from "@/lib/api";
import styles from "./reviewer-view.module.css";

const PDF_ERROR_MESSAGE = "This PDF could not be rendered.";
const CLASS_CODE_PROMPT = "Enter your class code to open this file.";
const WRONG_CODE_MESSAGE = "That code is not right.";

function isUnauthorizedPdfError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "status" in error &&
    (error as { status?: unknown }).status === 401
  );
}

export function PdfViewer({ url }: { url: string }) {
  const inputId = useId();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState<number | null>(null);
  const [error, setError] = useState<"document" | "page" | null>(null);
  const [codeRequired, setCodeRequired] = useState(false);
  const [code, setCode] = useState("");
  const [codeError, setCodeError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const documentRef = useRef<import("pdfjs-dist").PDFDocumentProxy | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const pdfjsLib = await import("pdfjs-dist");
      pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
        "pdfjs-dist/build/pdf.worker.min.mjs",
        import.meta.url,
      ).toString();
      try {
        const document_ = await pdfjsLib.getDocument(url).promise;
        if (cancelled) return;
        documentRef.current = document_;
        setCodeRequired(false);
        setCodeError(null);
        setError(null);
        setPageCount(document_.numPages);
        setPageNumber(1);
      } catch (err) {
        if (cancelled) return;
        if (isUnauthorizedPdfError(err)) {
          setCodeRequired(true);
          setError(null);
        } else {
          setCodeRequired(false);
          setError("document");
        }
      }
    })();
    return () => {
      cancelled = true;
      documentRef.current?.destroy();
      documentRef.current = null;
    };
  }, [url, loadAttempt]);

  useEffect(() => {
    const document_ = documentRef.current;
    const canvas = canvasRef.current;
    if (!document_ || !canvas) return;
    let cancelled = false;
    let renderTask: import("pdfjs-dist").RenderTask | null = null;
    (async () => {
      try {
        const page = await document_.getPage(pageNumber);
        if (cancelled) return;
        const viewport = page.getViewport({ scale: 1.35 });
        canvas.width = viewport.width;
        canvas.height = viewport.height;
        const context = canvas.getContext("2d");
        if (!context) {
          setError("page");
          return;
        }
        renderTask = page.render({ canvasContext: context, viewport });
        await renderTask.promise;
      } catch {
        if (cancelled) return;
        setError("page");
      } finally {
        renderTask = null;
      }
    })();
    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [pageNumber, pageCount]);

  function changePage(offset: number) {
    setError(null);
    setPageNumber((page) => Math.min(pageCount ?? page, Math.max(1, page + offset)));
  }

  async function handleCodeSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setSubmitting(true);
    setCodeError(null);
    try {
      await api.submitClassCode(code);
      setCodeRequired(false);
      setPageCount(null);
      setLoadAttempt((attempt) => attempt + 1);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setCodeError(WRONG_CODE_MESSAGE);
      } else {
        setCodeRequired(false);
        setError("document");
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (codeRequired) {
    return (
      <form className={styles.classCodeForm} onSubmit={handleCodeSubmit}>
        <p>{CLASS_CODE_PROMPT}</p>
        <label htmlFor={inputId}>Class code</label>
        <div className={styles.classCodeRow}>
          <input
            id={inputId}
            type="text"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            disabled={submitting}
          />
          <button type="submit" disabled={submitting}>
            Open
          </button>
        </div>
        {codeError && (
          <p className={styles.classCodeError} role="alert">
            {codeError}
          </p>
        )}
      </form>
    );
  }

  if (error === "document") return <p className={styles.pdfError}>{PDF_ERROR_MESSAGE}</p>;

  return (
    <div className={styles.pdfPane}>
      <div className={styles.pdfCanvasWrap}>
        {error === "page" ? (
          <p className={styles.pdfError} role="alert">
            {PDF_ERROR_MESSAGE}
          </p>
        ) : (
          <canvas ref={canvasRef} />
        )}
      </div>
      {pageCount && (
        <div className={styles.pdfControls}>
          <button type="button" onClick={() => changePage(-1)} disabled={pageNumber <= 1}>
            ← Prev
          </button>
          <span>
            Page {pageNumber} of {pageCount}
          </span>
          <button type="button" onClick={() => changePage(1)} disabled={pageNumber >= pageCount}>
            Next →
          </button>
        </div>
      )}
    </div>
  );
}
