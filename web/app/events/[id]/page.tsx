"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import AdminShell from "@/components/AdminShell";
import Uploader from "@/components/Uploader";
import { ConfirmButton, ErrorNote, ProgressBar, Spinner } from "@/components/ui";
import { api, ApiError, EventT, formatDate, PhotoT, Stats } from "@/lib/api";

export default function EventPage() {
  return (
    <AdminShell>
      <EventDetail />
    </AdminShell>
  );
}

function EventDetail() {
  const { id } = useParams<{ id: string }>();
  const [ev, setEv] = useState<EventT | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");
  const [photosKey, setPhotosKey] = useState(0);

  const refreshStats = useCallback(async () => {
    const s = await api<Stats>(`/api/events/${id}/status`).catch(() => null);
    if (s) setStats(s);
    return s;
  }, [id]);

  useEffect(() => {
    api<EventT>(`/api/events/${id}`).then((e) => { setEv(e); setStats(e.stats ?? null); }).catch((e) => setError(e.message));
  }, [id]);

  // poll while photos are being processed
  const working = (stats?.queued ?? 0) + (stats?.processing ?? 0) > 0;
  const wasWorking = useRef(false);
  useEffect(() => {
    if (!working) {
      if (wasWorking.current) setPhotosKey((k) => k + 1);
      wasWorking.current = false;
      return;
    }
    wasWorking.current = true;
    const t = setInterval(refreshStats, 3000);
    return () => clearInterval(t);
  }, [working, refreshStats]);

  if (error) return <ErrorNote>{error}</ErrorNote>;
  if (!ev) return <div className="flex justify-center py-20 text-muted"><Spinner /></div>;

  return (
    <>
      <Link href="/events" className="hint hover:text-ink">← All events</Link>
      <div className="mt-2 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-3xl">{ev.name}</h1>
          <p className="hint">{formatDate(ev.event_date)}{ev.event_date ? " · " : ""}Deletes itself on {formatDate(ev.expires_at)}</p>
        </div>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_340px]">
        <div className="space-y-6">
          <section className="card p-5">
            <h2 className="text-lg font-semibold">Upload photos</h2>
            <div className="mt-4">
              <Uploader eventId={ev.id} onQueued={refreshStats} />
            </div>
            {stats && <Processing stats={stats} onRetry={async () => { await api(`/api/events/${ev.id}/photos/retry-failed`, { method: "POST" }); refreshStats(); }} />}
          </section>
          <Photos eventId={ev.id} reloadKey={photosKey} onChange={refreshStats} />
          <Removals eventId={ev.id} onChange={() => setPhotosKey((k) => k + 1)} />
        </div>
        <aside className="space-y-6">
          <Share ev={ev} onChange={setEv} />
          <Settings ev={ev} onChange={setEv} />
        </aside>
      </div>
    </>
  );
}

function Processing({ stats, onRetry }: { stats: Stats; onRetry: () => void }) {
  if (!stats.total) return null;
  const finished = stats.done + stats.failed;
  return (
    <div className="mt-6 border-t border-line pt-5" aria-live="polite">
      <div className="flex items-center justify-between text-sm">
        <span className="font-medium">
          {finished < stats.total ? <>Finding faces… {finished} of {stats.total}</> : <>All {stats.total} photos processed</>}
        </span>
        <span className="text-muted">{stats.faces} faces found</span>
      </div>
      <div className="mt-2"><ProgressBar value={finished / stats.total} tone={finished === stats.total ? "good" : "accent"} /></div>
      {stats.failed > 0 && (
        <p className="mt-2 text-sm text-bad">
          {stats.failed} photo(s) couldn&rsquo;t be processed.{" "}
          <button className="font-semibold underline" onClick={onRetry}>Try them again</button>
        </p>
      )}
    </div>
  );
}

function Photos({ eventId, reloadKey, onChange }: { eventId: string; reloadKey: number; onChange: () => void }) {
  const [data, setData] = useState<{ total: number; photos: PhotoT[] } | null>(null);
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState("");
  const [open, setOpen] = useState<PhotoT | null>(null);
  const per = 60;

  const load = useCallback(() => {
    api<{ total: number; photos: PhotoT[] }>(`/api/events/${eventId}/photos?page=${page}&per_page=${per}${filter ? `&status=${filter}` : ""}`).then(setData).catch(() => {});
  }, [eventId, page, filter]);
  useEffect(load, [load, reloadKey]);

  async function remove(p: PhotoT) {
    await api(`/api/events/${eventId}/photos/${p.id}`, { method: "DELETE" });
    setOpen(null);
    load();
    onChange();
  }

  const pages = data ? Math.max(1, Math.ceil(data.total / per)) : 1;
  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Photos {data ? <span className="font-normal text-muted">({data.total})</span> : null}</h2>
        <div className="flex gap-1 rounded-xl bg-paper p-1 text-sm" role="tablist">
          {[["", "All"], ["done", "Ready"], ["queued", "Waiting"], ["failed", "Failed"]].map(([v, l]) => (
            <button key={v} role="tab" aria-selected={filter === v}
              className={`min-h-9 rounded-lg px-3 ${filter === v ? "bg-card font-semibold shadow-sm" : "text-muted"}`}
              onClick={() => { setFilter(v); setPage(1); }}>{l}</button>
          ))}
        </div>
      </div>
      {data && data.photos.length === 0 && <p className="hint mt-6">No photos here yet.</p>}
      <ul className="mt-4 grid grid-cols-3 gap-2 sm:grid-cols-4 md:grid-cols-6">
        {data?.photos.map((p) => (
          <li key={p.id}>
            <button className="group relative block aspect-square w-full overflow-hidden rounded-lg bg-paper" onClick={() => setOpen(p)}>
              {p.thumb_url
                // eslint-disable-next-line @next/next/no-img-element
                ? <img src={p.thumb_url} alt={p.filename} loading="lazy" className="h-full w-full object-cover transition group-hover:scale-105" />
                : <span className="flex h-full items-center justify-center p-1 text-xs text-muted">{p.status === "failed" ? "Failed" : "Processing…"}</span>}
              {p.status === "done" && <span className="absolute bottom-1 right-1 rounded bg-black/60 px-1.5 text-[11px] text-white">{p.face_count} 👤</span>}
            </button>
          </li>
        ))}
      </ul>
      {pages > 1 && (
        <div className="mt-4 flex items-center justify-center gap-3 text-sm">
          <button className="btn-ghost min-h-9" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="text-muted">Page {page} of {pages}</span>
          <button className="btn-ghost min-h-9" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      )}
      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4" onClick={() => setOpen(null)}>
          <div className="max-h-full w-full max-w-3xl" onClick={(e) => e.stopPropagation()}>
            {open.web_url
              // eslint-disable-next-line @next/next/no-img-element
              ? <img src={open.web_url} alt={open.filename} className="mx-auto max-h-[75vh] rounded-lg object-contain" />
              : <p className="text-center text-white">{open.error || "Not processed yet."}</p>}
            <div className="mt-3 flex items-center justify-between gap-3 text-white">
              <span className="truncate text-sm">{open.filename}{open.status === "done" ? ` · ${open.face_count} face(s)` : ""}</span>
              <div className="flex gap-2">
                <button className="btn-ghost" onClick={() => setOpen(null)}>Close</button>
                <ConfirmButton onConfirm={() => remove(open)}>Delete photo</ConfirmButton>
              </div>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

type Removal = { id: string; contact: string; message: string; status: string; created_at: string; photos: { id: string; thumb_url: string | null }[] };

function Removals({ eventId, onChange }: { eventId: string; onChange: () => void }) {
  const [rows, setRows] = useState<Removal[]>([]);
  const load = useCallback(() => { api<Removal[]>(`/api/events/${eventId}/removal-requests`).then(setRows).catch(() => {}); }, [eventId]);
  useEffect(load, [load]);
  if (!rows.length) return null;

  async function setStatus(r: Removal, status: string) {
    await api(`/api/events/${eventId}/removal-requests/${r.id}`, { method: "PATCH", json: { status } });
    load();
  }
  async function deleteAll(r: Removal) {
    for (const p of r.photos) await api(`/api/events/${eventId}/photos/${p.id}`, { method: "DELETE" }).catch(() => {});
    await setStatus(r, "done");
    onChange();
  }

  return (
    <section className="card p-5">
      <h2 className="text-lg font-semibold">Removal requests</h2>
      <ul className="mt-4 divide-y divide-line">
        {rows.map((r) => (
          <li key={r.id} className="py-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <p className="font-medium">{r.contact}</p>
                <p className="hint">{new Date(r.created_at).toLocaleString()} · {r.status}</p>
              </div>
              {r.status === "open" && (
                <div className="flex flex-wrap gap-2">
                  {r.photos.length > 0 && <ConfirmButton onConfirm={() => deleteAll(r)}>Delete {r.photos.length} photo(s)</ConfirmButton>}
                  <button className="btn-ghost" onClick={() => setStatus(r, "done")}>Mark done</button>
                  <button className="btn-ghost" onClick={() => setStatus(r, "dismissed")}>Dismiss</button>
                </div>
              )}
            </div>
            {r.message && <p className="mt-2 whitespace-pre-wrap text-sm">{r.message}</p>}
            {r.photos.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {r.photos.map((p) => p.thumb_url && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img key={p.id} src={p.thumb_url} alt="" className="h-16 w-16 rounded-md object-cover" />
                ))}
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Share({ ev, onChange }: { ev: EventT; onChange: (e: EventT) => void }) {
  const [copied, setCopied] = useState(false);
  const [v, setV] = useState(0);
  return (
    <section className="card p-5">
      <h2 className="text-lg font-semibold">Guest QR code</h2>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={`/api/events/${ev.id}/qr.png?v=${v}`} alt="QR code for guests" className="mx-auto mt-4 w-48 rounded-lg border border-line" />
      <div className="mt-4 grid grid-cols-2 gap-2">
        <Link href={`/events/${ev.id}/print`} className="btn-primary">Print</Link>
        <a href={`/api/events/${ev.id}/qr.svg?v=${v}`} className="btn-ghost" download>Download</a>
      </div>
      <button
        className="btn-ghost mt-2 w-full"
        onClick={async () => { await navigator.clipboard.writeText(ev.guest_url); setCopied(true); setTimeout(() => setCopied(false), 1500); }}
      >
        {copied ? "Link copied" : "Copy guest link"}
      </button>
      <p className="hint mt-3 break-all">{ev.guest_url}</p>
      <div className="mt-3">
        <ConfirmButton className="text-sm font-semibold text-accent" confirmText="Old QR stops working — tap again"
          onConfirm={async () => { onChange(await api<EventT>(`/api/events/${ev.id}/rotate-token`, { method: "POST" })); setV((x) => x + 1); }}>
          Make a new QR code
        </ConfirmButton>
      </div>
    </section>
  );
}

function Settings({ ev, onChange }: { ev: EventT; onChange: (e: EventT) => void }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [threshold, setThreshold] = useState(ev.match_threshold);
  const [pinMode, setPinMode] = useState<"keep" | "set" | "remove">("keep");
  const cover = useRef<HTMLInputElement>(null);

  async function save(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body: Record<string, unknown> = {
      name: f.get("name"),
      event_date: f.get("event_date") || null,
      match_threshold: threshold,
      liveness_required: f.get("liveness") === "on",
      contact_email: f.get("contact_email") || null,
      expires_at: new Date(`${f.get("expires_at")}T23:59:00`).toISOString(),
    };
    if (pinMode === "set") body.pin = f.get("pin");
    if (pinMode === "remove") body.pin = "";
    setBusy(true); setError("");
    try {
      onChange(await api<EventT>(`/api/events/${ev.id}`, { method: "PATCH", json: body }));
      setPinMode("keep");
      setSaved(true); setTimeout(() => setSaved(false), 1500);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't save.");
    } finally { setBusy(false); }
  }

  async function uploadCover(file: File) {
    const fd = new FormData();
    fd.append("file", file);
    try { onChange(await api<EventT>(`/api/events/${ev.id}/cover`, { method: "POST", body: fd })); }
    catch (err) { setError(err instanceof ApiError ? err.message : "Cover upload failed."); }
  }

  return (
    <section className="card p-5">
      <h2 className="text-lg font-semibold">Settings</h2>
      <form onSubmit={save} className="mt-4 space-y-4">
        <div>
          <span className="label">Cover image</span>
          <button type="button" onClick={() => cover.current?.click()} className="block aspect-[16/9] w-full overflow-hidden rounded-xl border border-dashed border-line bg-paper text-sm text-muted">
            {ev.cover_url
              // eslint-disable-next-line @next/next/no-img-element
              ? <img src={ev.cover_url} alt="Cover" className="h-full w-full object-cover" />
              : "Add a cover photo"}
          </button>
          <input ref={cover} type="file" accept="image/*" className="hidden" onChange={(e) => e.target.files?.[0] && uploadCover(e.target.files[0])} />
        </div>
        <div>
          <label className="label" htmlFor="s-name">Name</label>
          <input className="input" id="s-name" name="name" defaultValue={ev.name} required />
        </div>
        <div>
          <label className="label" htmlFor="s-date">Date</label>
          <input className="input" id="s-date" name="event_date" type="date" defaultValue={ev.event_date ?? ""} />
        </div>
        <div>
          <span className="label">Guest PIN</span>
          {pinMode === "set" ? (
            <input className="input" name="pin" inputMode="numeric" pattern="\d{4,8}" placeholder="4–8 digits" required autoFocus />
          ) : (
            <div className="flex items-center justify-between gap-2 text-sm">
              <span className={pinMode === "remove" ? "text-bad" : "text-muted"}>
                {pinMode === "remove" ? "PIN will be removed" : ev.has_pin ? "Guests need a PIN" : "No PIN"}
              </span>
              <span className="flex gap-3">
                <button type="button" className="font-semibold text-accent" onClick={() => setPinMode("set")}>{ev.has_pin ? "Change" : "Add PIN"}</button>
                {ev.has_pin && pinMode !== "remove" && <button type="button" className="font-semibold text-accent" onClick={() => setPinMode("remove")}>Remove</button>}
              </span>
            </div>
          )}
        </div>
        <div>
          <label className="label" htmlFor="s-th">Match strictness: {threshold.toFixed(2)}</label>
          <input id="s-th" type="range" min={0.3} max={0.7} step={0.01} value={threshold} onChange={(e) => setThreshold(+e.target.value)} className="w-full accent-[var(--color-accent)]" />
          <p className="hint flex justify-between"><span>More photos, more mistakes</span><span>Fewer, surer</span></p>
          <p className="hint mt-1">0.45 suits most events. Raise it if guests see strangers; lower it if they miss photos.</p>
        </div>
        <label className="flex items-start gap-3 text-sm">
          <input type="checkbox" name="liveness" defaultChecked={ev.liveness_required} className="mt-1 h-4 w-4 accent-[var(--color-accent)]" />
          <span><b>Head-turn check</b><br /><span className="text-muted">Guests turn their head a little while taking the selfie, so a printed photo of someone else won&rsquo;t work.</span></span>
        </label>
        <div>
          <label className="label" htmlFor="s-contact">Contact for removal requests</label>
          <input className="input" id="s-contact" name="contact_email" type="email" defaultValue={ev.contact_email ?? ""} />
        </div>
        <div>
          <label className="label" htmlFor="s-exp">Delete everything on</label>
          <input className="input" id="s-exp" name="expires_at" type="date" defaultValue={ev.expires_at.slice(0, 10)} required />
        </div>
        <ErrorNote>{error}</ErrorNote>
        <button className="btn-primary w-full" disabled={busy}>{busy && <Spinner />}{saved ? "Saved" : "Save settings"}</button>
      </form>
      <div className="mt-6 border-t border-line pt-5">
        <p className="text-sm font-semibold">Delete event</p>
        <p className="hint mt-1">Removes every photo, face and the QR code. This can&rsquo;t be undone.</p>
        <ConfirmButton className="btn-danger mt-3 w-full" confirmText="Tap again to delete everything"
          onConfirm={async () => { await api(`/api/events/${ev.id}`, { method: "DELETE" }); router.replace("/events"); }}>
          Delete event
        </ConfirmButton>
      </div>
    </section>
  );
}
