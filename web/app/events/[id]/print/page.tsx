"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import AdminShell from "@/components/AdminShell";
import { Spinner } from "@/components/ui";
import { api, EventT, formatDate } from "@/lib/api";

export default function PrintPage() {
  return (
    <AdminShell>
      <Poster />
    </AdminShell>
  );
}

function Poster() {
  const { id } = useParams<{ id: string }>();
  const [ev, setEv] = useState<EventT | null>(null);
  useEffect(() => { api<EventT>(`/api/events/${id}`).then(setEv); }, [id]);
  if (!ev) return <div className="flex justify-center py-20 text-muted"><Spinner /></div>;
  return (
    <>
      <div className="no-print mb-6 flex justify-between gap-3">
        <a href={`/events/${id}`} className="hint hover:text-ink">← Back to event</a>
        <button className="btn-primary" onClick={() => window.print()}>Print</button>
      </div>
      <article className="mx-auto flex aspect-[1/1.414] max-w-xl flex-col items-center justify-center border border-line bg-white p-12 text-center print:max-w-none print:border-0">
        <p className="text-sm uppercase tracking-[0.25em] text-muted">Find your photos</p>
        <h1 className="mt-4 font-display text-4xl leading-tight">{ev.name}</h1>
        {ev.event_date && <p className="mt-2 text-muted">{formatDate(ev.event_date)}</p>}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={`/api/events/${id}/qr.svg`} alt="QR code" className="mt-10 w-64" />
        <ol className="mt-10 space-y-1 text-lg">
          <li>1. Scan with your phone camera</li>
          <li>2. Take a quick selfie</li>
          <li>3. See every photo you&rsquo;re in</li>
        </ol>
        <p className="mt-10 max-w-xs text-xs text-muted">
          Your selfie is only used to find your photos and is never saved. Photos are deleted after the event period ends.
        </p>
      </article>
    </>
  );
}
