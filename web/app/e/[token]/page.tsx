"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import Camera from "@/components/Camera";
import { ErrorNote, Spinner } from "@/components/ui";
import { api, ApiError, formatDate, MatchT } from "@/lib/api";

type Info = { name: string; event_date: string | null; cover_url: string | null; needs_pin: boolean; liveness_required: boolean; has_contact: boolean };
type Result = { count: number; results: MatchT[]; download_token: string | null };
type Stage = "loading" | "missing" | "consent" | "camera" | "searching" | "results" | "removal" | "removal-sent";

export default function GuestPage() {
  const { token } = useParams<{ token: string }>();
  const [info, setInfo] = useState<Info | null>(null);
  const [stage, setStage] = useState<Stage>("loading");
  const [session, setSession] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [viewer, setViewer] = useState<number | null>(null);
  const [removeIds, setRemoveIds] = useState<string[]>([]);
  const key = `ef-session-${token}`;

  useEffect(() => {
    api<Info>(`/api/g/${token}`)
      .then((i) => {
        setInfo(i);
        const s = sessionStorage.getItem(key);
        if (s) setSession(s);
        setStage("consent");
      })
      .catch(() => setStage("missing"));
  }, [token, key]);

  async function agree(pin: string) {
    setError("");
    try {
      const r = await api<{ session: string }>(`/api/g/${token}/session`, { method: "POST", json: { consent: true, pin: pin || null } });
      sessionStorage.setItem(key, r.session);
      setSession(r.session);
      setStage("camera");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong.");
    }
  }

  async function search(frames: string[]) {
    setStage("searching");
    setError("");
    try {
      const r = await api<Result>(`/api/g/${token}/search`, {
        method: "POST", json: { frames }, headers: { "X-Guest-Session": session ?? "" },
      });
      frames.length = 0;
      setResult(r);
      setStage("results");
    } catch (e) {
      frames.length = 0;
      if (e instanceof ApiError && e.code === "no_session") {
        sessionStorage.removeItem(key);
        setSession(null);
        setStage("consent");
      } else {
        setStage("camera");
      }
      setError(e instanceof ApiError ? e.message : "We couldn't search right now. Check your connection and try again.");
    }
  }

  if (stage === "loading") return <Shell><div className="flex justify-center py-24 text-muted"><Spinner /></div></Shell>;
  if (stage === "missing" || !info) {
    return (
      <Shell>
        <div className="py-20 text-center">
          <p className="font-display text-3xl">Link not found</p>
          <p className="hint mt-3">This event link isn&rsquo;t valid or the event has ended and its photos were deleted.</p>
        </div>
      </Shell>
    );
  }

  return (
    <Shell info={info}>
      {stage === "consent" && <Consent info={info} hasSession={!!session} error={error} onAgree={agree} onContinue={() => setStage("camera")} />}
      {stage === "camera" && (
        <>
          {error && <div className="mb-4"><ErrorNote>{error}</ErrorNote></div>}
          <Camera liveness={info.liveness_required} onFrames={search} onCancel={() => { setError(""); setStage("consent"); }} />
        </>
      )}
      {stage === "searching" && (
        <div className="flex flex-col items-center py-24 text-center">
          <Spinner className="h-8 w-8 text-accent" />
          <p className="mt-5 font-semibold">Looking through the photos…</p>
          <p className="hint mt-1">This takes a few seconds.</p>
        </div>
      )}
      {stage === "results" && result && (
        result.count === 0 ? (
          <div className="py-10 text-center">
            <p className="font-display text-3xl">No photos found yet</p>
            <p className="hint mx-auto mt-3 max-w-xs">
              Try again with better lighting: face a window or lamp, hold the phone at eye level, and remove sunglasses or a hat.
              If photos are still being uploaded, check back later.
            </p>
            <button className="btn-primary mt-8 w-full" onClick={() => { setError(""); setStage("camera"); }}>Try again</button>
          </div>
        ) : (
          <>
            <div className="flex items-end justify-between gap-3">
              <div>
                <p className="font-display text-3xl">{result.count} photo{result.count === 1 ? "" : "s"} of you</p>
                <p className="hint">Best matches first. Tap a photo to view or save it.</p>
              </div>
            </div>
            <a href={`/api/g/${token}/zip?d=${encodeURIComponent(result.download_token ?? "")}`} className="btn-primary mt-5 w-full">
              Download all ({result.count})
            </a>
            <ul className="mt-5 grid grid-cols-3 gap-1.5">
              {result.results.map((m, i) => (
                <li key={m.photo_id}>
                  <button className="block aspect-square w-full overflow-hidden rounded-lg bg-line" onClick={() => setViewer(i)}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={m.thumb_url} alt={`Photo ${i + 1}`} loading="lazy" className="h-full w-full object-cover" />
                  </button>
                </li>
              ))}
            </ul>
            <p className="hint mt-6 text-center">Links work for about 10 minutes. Take a new selfie to see them again later.</p>
            <button className="btn-ghost mt-3 w-full" onClick={() => setStage("camera")}>Search again</button>
          </>
        )
      )}
      {stage === "removal" && (
        <Removal token={token} photoIds={removeIds} onDone={() => setStage("removal-sent")} onCancel={() => setStage(result ? "results" : "consent")} />
      )}
      {stage === "removal-sent" && (
        <div className="py-16 text-center">
          <p className="font-display text-3xl">Request sent</p>
          <p className="hint mt-3">The photographer has been asked to remove the photos. They may contact you to confirm.</p>
          <button className="btn-ghost mt-8 w-full" onClick={() => setStage(result ? "results" : "consent")}>Back</button>
        </div>
      )}

      {stage !== "removal" && stage !== "removal-sent" && info.has_contact && (
        <p className="hint mt-10 text-center">
          In a photo you don&rsquo;t want shared?{" "}
          <button className="font-semibold text-accent underline-offset-2 hover:underline" onClick={() => { setRemoveIds([]); setStage("removal"); }}>
            Ask for it to be removed
          </button>
        </p>
      )}

      {viewer !== null && result && (
        <Viewer
          items={result.results}
          index={viewer}
          onIndex={setViewer}
          onClose={() => setViewer(null)}
          onRemove={(id) => { setViewer(null); setRemoveIds([id]); setStage("removal"); }}
        />
      )}
    </Shell>
  );
}

function Shell({ info, children }: { info?: Info; children: React.ReactNode }) {
  return (
    <main className="mx-auto min-h-dvh max-w-md px-5 pb-10 pt-6">
      {info && (
        <header className="mb-6 text-center">
          {info.cover_url && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={info.cover_url} alt="" className="mb-5 aspect-[16/9] w-full rounded-[var(--radius-card)] object-cover" />
          )}
          <h1 className="font-display text-2xl leading-tight">{info.name}</h1>
          {info.event_date && <p className="hint">{formatDate(info.event_date)}</p>}
        </header>
      )}
      {children}
    </main>
  );
}

function Consent({ info, hasSession, error, onAgree, onContinue }: {
  info: Info; hasSession: boolean; error: string; onAgree: (pin: string) => void; onContinue: () => void;
}) {
  const [pin, setPin] = useState("");
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  return (
    <div className="card p-5">
      <h2 className="font-display text-2xl">Find your photos with a selfie</h2>
      <ul className="mt-4 space-y-3 text-[15px]">
        <li className="flex gap-3"><span aria-hidden>📷</span><span>You&rsquo;ll take a quick live selfie with your front camera. Photos from your gallery can&rsquo;t be used, so nobody can search with someone else&rsquo;s picture.</span></li>
        <li className="flex gap-3"><span aria-hidden>🔍</span><span>Your face is used <b>only</b> to find photos of you from this event.</span></li>
        <li className="flex gap-3"><span aria-hidden>🗑️</span><span>Your selfie is processed in memory and thrown away straight after. It is never saved, and no face data about you is kept.</span></li>
        {info.liveness_required && <li className="flex gap-3"><span aria-hidden>↔️</span><span>We&rsquo;ll ask you to turn your head slightly, to check it&rsquo;s really you.</span></li>}
      </ul>
      {hasSession ? (
        <button className="btn-primary mt-6 w-full" onClick={onContinue}>Open camera</button>
      ) : (
        <form className="mt-6 space-y-4" onSubmit={async (e) => { e.preventDefault(); setBusy(true); await onAgree(pin); setBusy(false); }}>
          {info.needs_pin && (
            <div>
              <label className="label" htmlFor="pin">Event PIN</label>
              <input className="input text-center text-lg tracking-[0.4em]" id="pin" inputMode="numeric" autoComplete="off" maxLength={8} required
                value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
              <p className="hint mt-1">Ask the host for the PIN.</p>
            </div>
          )}
          <label className="flex items-start gap-3 text-[15px]">
            <input type="checkbox" className="mt-1 h-5 w-5 shrink-0 accent-[var(--color-accent)]" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
            <span>I agree to my selfie being used to find my photos from this event.</span>
          </label>
          <ErrorNote>{error}</ErrorNote>
          <button className="btn-primary w-full" disabled={!checked || busy}>{busy && <Spinner />}Agree and open camera</button>
        </form>
      )}
    </div>
  );
}

function Viewer({ items, index, onIndex, onClose, onRemove }: {
  items: MatchT[]; index: number; onIndex: (i: number) => void; onClose: () => void; onRemove: (id: string) => void;
}) {
  const m = items[index];
  const [touchX, setTouchX] = useState<number | null>(null);
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight" && index < items.length - 1) onIndex(index + 1);
      if (e.key === "ArrowLeft" && index > 0) onIndex(index - 1);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [index, items.length, onClose, onIndex]);
  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-black" role="dialog" aria-modal="true">
      <div className="flex items-center justify-between p-3 text-white">
        <button className="btn min-h-11 px-3 text-white" onClick={onClose}>Close</button>
        <span className="text-sm tabular-nums text-white/70">{index + 1} / {items.length}</span>
        <a href={m.download_url} className="btn min-h-11 px-3 text-white" download>Save</a>
      </div>
      <div
        className="flex flex-1 items-center justify-center overflow-hidden"
        onTouchStart={(e) => setTouchX(e.touches[0].clientX)}
        onTouchEnd={(e) => {
          if (touchX === null) return;
          const dx = e.changedTouches[0].clientX - touchX;
          if (dx < -50 && index < items.length - 1) onIndex(index + 1);
          if (dx > 50 && index > 0) onIndex(index - 1);
          setTouchX(null);
        }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img key={m.photo_id} src={m.web_url} alt={`Photo ${index + 1}`} className="max-h-full max-w-full object-contain" />
      </div>
      <div className="flex items-center justify-between p-3">
        <button className="btn min-h-11 px-3 text-white disabled:opacity-30" disabled={index === 0} onClick={() => onIndex(index - 1)}>← Prev</button>
        <button className="text-sm text-white/70 underline" onClick={() => onRemove(m.photo_id)}>Not me / remove</button>
        <button className="btn min-h-11 px-3 text-white disabled:opacity-30" disabled={index === items.length - 1} onClick={() => onIndex(index + 1)}>Next →</button>
      </div>
    </div>
  );
}

function Removal({ token, photoIds, onDone, onCancel }: { token: string; photoIds: string[]; onDone: () => void; onCancel: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="card space-y-4 p-5"
      onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        setBusy(true);
        try {
          await api(`/api/g/${token}/removal`, { method: "POST", json: { contact: f.get("contact"), message: f.get("message"), photo_ids: photoIds.length ? photoIds : null } });
          onDone();
        } catch (err) {
          setError(err instanceof ApiError ? err.message : "Couldn't send the request.");
          setBusy(false);
        }
      }}
    >
      <h2 className="font-display text-2xl">Ask for a photo to be removed</h2>
      <p className="hint">{photoIds.length ? "The photo you were viewing is attached to this request." : "Describe which photos, e.g. the time or what you were wearing."} The photographer will see this.</p>
      <div>
        <label className="label" htmlFor="contact">Your email or phone</label>
        <input className="input" id="contact" name="contact" required minLength={3} autoComplete="email" />
      </div>
      <div>
        <label className="label" htmlFor="message">Message</label>
        <textarea className="input min-h-28 py-2.5" id="message" name="message" maxLength={2000} />
      </div>
      <ErrorNote>{error}</ErrorNote>
      <button className="btn-primary w-full" disabled={busy}>{busy && <Spinner />}Send request</button>
      <button type="button" className="btn-ghost w-full" onClick={onCancel}>Cancel</button>
    </form>
  );
}
