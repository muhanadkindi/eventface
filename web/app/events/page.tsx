"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import AdminShell from "@/components/AdminShell";
import { ErrorNote, Spinner } from "@/components/ui";
import { api, ApiError, EventT, formatDate } from "@/lib/api";

export default function EventsPage() {
  return (
    <AdminShell>
      <Events />
    </AdminShell>
  );
}

function Events() {
  const router = useRouter();
  const [events, setEvents] = useState<EventT[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<EventT[]>("/api/events").then(setEvents).catch((e) => setError(e.message));
  }, []);

  async function create(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      const ev = await api<EventT>("/api/events", {
        method: "POST",
        json: {
          name: f.get("name"),
          event_date: f.get("event_date") || null,
          pin: (f.get("pin") as string) || null,
        },
      });
      router.push(`/events/${ev.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't create the event.");
      setBusy(false);
    }
  }

  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl">Your events</h1>
          <p className="hint mt-1">Each event has its own QR code, photos and settings.</p>
        </div>
        {!creating && <button className="btn-primary" onClick={() => setCreating(true)}>New event</button>}
      </div>

      {creating && (
        <form onSubmit={create} className="card mt-6 grid gap-4 p-5 sm:grid-cols-[2fr_1fr_1fr_auto] sm:items-end">
          <div>
            <label className="label" htmlFor="name">Event name</label>
            <input className="input" id="name" name="name" required placeholder="Sara & Omar's wedding" autoFocus />
          </div>
          <div>
            <label className="label" htmlFor="event_date">Date</label>
            <input className="input" id="event_date" name="event_date" type="date" />
          </div>
          <div>
            <label className="label" htmlFor="pin">PIN <span className="font-normal text-muted">(optional)</span></label>
            <input className="input" id="pin" name="pin" inputMode="numeric" pattern="\d{4,8}" placeholder="4–8 digits" />
          </div>
          <div className="flex gap-2">
            <button className="btn-ghost" type="button" onClick={() => setCreating(false)}>Cancel</button>
            <button className="btn-primary" disabled={busy}>{busy && <Spinner />}Create</button>
          </div>
        </form>
      )}
      <div className="mt-4"><ErrorNote>{error}</ErrorNote></div>

      {events === null && !error && <div className="mt-16 flex justify-center text-muted"><Spinner /></div>}
      {events?.length === 0 && !creating && (
        <div className="card mt-8 p-10 text-center">
          <p className="font-display text-2xl">No events yet</p>
          <p className="hint mt-2">Create one, upload the photos, then print its QR code for the venue.</p>
          <button className="btn-primary mt-6" onClick={() => setCreating(true)}>Create your first event</button>
        </div>
      )}
      <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {events?.map((ev) => (
          <li key={ev.id}>
            <Link href={`/events/${ev.id}`} className="card block overflow-hidden transition hover:shadow-md">
              <div className="aspect-[16/9] bg-accent-soft">
                {ev.cover_url
                  // eslint-disable-next-line @next/next/no-img-element
                  ? <img src={ev.cover_url} alt="" className="h-full w-full object-cover" />
                  : <div className="flex h-full items-center justify-center font-display text-4xl text-accent/40">{ev.name.slice(0, 1)}</div>}
              </div>
              <div className="p-4">
                <p className="truncate font-semibold">{ev.name}</p>
                <p className="hint">{formatDate(ev.event_date) || "No date"}</p>
                <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                  <span><b>{ev.stats?.done ?? 0}</b> photos</span>
                  <span><b>{ev.stats?.faces ?? 0}</b> faces</span>
                  {(ev.stats?.queued || 0) + (ev.stats?.processing || 0) > 0 && (
                    <span className="text-warn">processing…</span>
                  )}
                  {!!ev.stats?.open_removals && <span className="text-bad">{ev.stats.open_removals} removal request(s)</span>}
                </p>
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
