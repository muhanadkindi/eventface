"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ErrorNote, ProgressBar } from "./ui";

const BATCH = 50;
const PARALLEL = 4;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

type Ticket = { name: string; photo_id: string; url: string; headers: Record<string, string> };
type Progress = {
  totalFiles: number; totalBytes: number; sentBytes: number; uploaded: number;
  skipped: number; rejected: string[]; failed: string[]; phase: "hashing" | "uploading" | "done" | "cancelled";
};

async function sha256Hex(file: File): Promise<string> {
  if (globalThis.crypto?.subtle) {
    const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
    return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
  }
  // Not a secure context (plain http on a LAN IP): no duplicate detection, still uploads.
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), (b) => b.toString(16).padStart(2, "0")).join("");
}

function put(t: Ticket, file: File, onProgress: (sent: number) => void, signal: { cancelled: boolean }) {
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", t.url);
    Object.entries(t.headers).forEach(([k, v]) => xhr.setRequestHeader(k, v));
    xhr.upload.onprogress = (e) => onProgress(e.loaded);
    xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error(`HTTP ${xhr.status}`)));
    xhr.onerror = () => reject(new Error("network"));
    const iv = setInterval(() => { if (signal.cancelled) { xhr.abort(); clearInterval(iv); reject(new Error("cancelled")); } }, 250);
    xhr.onloadend = () => clearInterval(iv);
    xhr.send(file);
  });
}

async function pool<T>(items: T[], n: number, fn: (item: T) => Promise<void>) {
  let i = 0;
  await Promise.all(Array.from({ length: Math.min(n, items.length) }, async () => {
    while (i < items.length) await fn(items[i++]);
  }));
}

export default function Uploader({ eventId, onQueued }: { eventId: string; onQueued: () => void }) {
  const [p, setP] = useState<Progress | null>(null);
  const [drag, setDrag] = useState(false);
  const [error, setError] = useState("");
  const signal = useRef({ cancelled: false });
  const input = useRef<HTMLInputElement>(null);
  const busy = p?.phase === "hashing" || p?.phase === "uploading";

  useEffect(() => {
    if (!busy) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [busy]);

  async function start(list: FileList | File[]) {
    const files = Array.from(list).filter((f) => TYPES.includes(f.type) || /\.(jpe?g|png|webp)$/i.test(f.name));
    const ignored = Array.from(list).length - files.length;
    if (!files.length) { setError("Choose JPEG, PNG or WebP photos."); return; }
    setError("");
    signal.current = { cancelled: false };
    const sent = new Map<File, number>();
    const prog: Progress = {
      totalFiles: files.length, totalBytes: files.reduce((a, f) => a + f.size, 0), sentBytes: 0,
      uploaded: 0, skipped: 0, rejected: [], failed: [], phase: "uploading",
    };
    const update = () => setP({ ...prog, sentBytes: Array.from(sent.values()).reduce((a, b) => a + b, 0) });
    if (ignored) prog.rejected.push(`${ignored} file(s) that aren't photos`);
    update();

    for (let b = 0; b < files.length && !signal.current.cancelled; b += BATCH) {
      const batch = files.slice(b, b + BATCH);
      const byName = new Map<string, File>();
      const meta: { name: string; size: number; type: string; sha256: string }[] = [];
      await pool(batch, PARALLEL, async (f) => {
        // names must be unique within a batch to match tickets back to files
        let name = f.name;
        for (let i = 2; byName.has(name); i++) name = f.name.replace(/(\.[^.]*)?$/, `-${i}$1`);
        byName.set(name, f);
        meta.push({ name, size: f.size, type: f.type || "image/jpeg", sha256: await sha256Hex(f) });
      });
      let res: { uploads: Ticket[]; skipped: { name: string }[]; rejected: { name: string; reason: string }[] };
      try {
        res = await api(`/api/events/${eventId}/uploads`, { method: "POST", json: { files: meta } });
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "Upload failed.");
        prog.phase = "done";
        update();
        return;
      }
      prog.skipped += res.skipped.length;
      res.skipped.forEach((s) => { const f = byName.get(s.name); if (f) sent.set(f, f.size); });
      res.rejected.forEach((r) => { prog.rejected.push(`${r.name}: ${r.reason}`); const f = byName.get(r.name); if (f) sent.set(f, f.size); });
      const ok: string[] = [];
      await pool(res.uploads, PARALLEL, async (t) => {
        const f = byName.get(t.name)!;
        for (let attempt = 0; attempt < 2; attempt++) {
          try {
            await put(t, f, (n) => { sent.set(f, n); update(); }, signal.current);
            ok.push(t.photo_id);
            prog.uploaded++;
            sent.set(f, f.size);
            update();
            return;
          } catch (e) {
            if ((e as Error).message === "cancelled") return;
          }
        }
        prog.failed.push(t.name);
        sent.set(f, f.size);
        update();
      });
      if (ok.length) {
        await api(`/api/events/${eventId}/uploads/complete`, { method: "POST", json: { photo_ids: ok } }).catch(() => {});
        onQueued();
      }
    }
    prog.phase = signal.current.cancelled ? "cancelled" : "done";
    update();
  }

  const pct = p && p.totalBytes ? (p.sentBytes / p.totalBytes) : 0;
  return (
    <div>
      <div
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); if (!busy) start(e.dataTransfer.files); }}
        className={`flex flex-col items-center justify-center rounded-[var(--radius-card)] border-2 border-dashed p-8 text-center transition ${drag ? "border-accent bg-accent-soft" : "border-line bg-card"}`}
      >
        <p className="font-semibold">Drop photos here</p>
        <p className="hint mt-1">JPEG, PNG or WebP · hundreds or thousands at once · duplicates are skipped</p>
        <input ref={input} type="file" multiple accept="image/jpeg,image/png,image/webp" className="hidden"
          onChange={(e) => { if (e.target.files) start(e.target.files); e.target.value = ""; }} />
        <button className="btn-primary mt-4" disabled={busy} onClick={() => input.current?.click()}>Choose photos</button>
      </div>
      <div className="mt-3"><ErrorNote>{error}</ErrorNote></div>
      {p && (
        <div className="mt-4 space-y-2" aria-live="polite">
          <div className="flex items-center justify-between text-sm">
            <span>
              {p.phase === "uploading" && <>Uploading {p.uploaded + p.skipped} of {p.totalFiles}…</>}
              {p.phase === "done" && <>Upload finished: {p.uploaded} new{p.skipped ? `, ${p.skipped} already here` : ""}.</>}
              {p.phase === "cancelled" && <>Stopped after {p.uploaded} photos.</>}
            </span>
            <span className="tabular-nums text-muted">{Math.round(pct * 100)}%</span>
          </div>
          <ProgressBar value={pct} tone={p.phase === "done" ? "good" : "accent"} />
          {busy && (
            <button className="text-sm font-semibold text-accent" onClick={() => { signal.current.cancelled = true; }}>Stop uploading</button>
          )}
          {p.failed.length > 0 && <p className="text-sm text-bad">{p.failed.length} didn&rsquo;t upload: {p.failed.slice(0, 5).join(", ")}{p.failed.length > 5 ? "…" : ""}. Drop them again to retry.</p>}
          {p.rejected.length > 0 && <p className="text-sm text-warn">Skipped {p.rejected.slice(0, 3).join("; ")}{p.rejected.length > 3 ? ` and ${p.rejected.length - 3} more` : ""}.</p>}
          {busy && <p className="hint">Keep this tab open until the upload finishes. Face processing continues on the server afterwards.</p>}
        </div>
      )}
    </div>
  );
}
