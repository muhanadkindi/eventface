"use client";

// Live selfie capture. There is deliberately no file input: only frames from the camera are sent.
import { useEffect, useRef, useState } from "react";

type Step = { prompt: string; arrow?: "left" | "right"; wait: number };

const LIVE_STEPS: Step[] = [
  { prompt: "Look straight at the camera", wait: 2200 },
  { prompt: "Slowly turn your head a little to the left", arrow: "left", wait: 1700 },
  { prompt: "Now a little to the right", arrow: "right", wait: 1900 },
];
const SINGLE: Step[] = [{ prompt: "Look straight at the camera", wait: 2500 }];
const MAX_W = 960;

export default function Camera({ liveness, onFrames, onCancel }: {
  liveness: boolean; onFrames: (frames: string[]) => void; onCancel: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const [running, setRunning] = useState(false);
  const [step, setStep] = useState(-1);
  const [count, setCount] = useState(0);
  const steps = liveness ? LIVE_STEPS : SINGLE;

  useEffect(() => {
    let alive = true;
    (async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        setError("This browser can't open the camera. Open the link in Safari or Chrome (the page must use https).");
        return;
      }
      try {
        const s = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 960 } }, audio: false,
        });
        if (!alive) { s.getTracks().forEach((t) => t.stop()); return; }
        stream.current = s;
        if (video.current) {
          video.current.srcObject = s;
          await video.current.play().catch(() => {});
        }
        setReady(true);
      } catch (e) {
        const name = (e as DOMException).name;
        setError(name === "NotAllowedError"
          ? "Camera access was blocked. Allow the camera for this site in your browser settings, then try again."
          : "We couldn't open the front camera.");
      }
    })();
    return () => {
      alive = false;
      stream.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  function grab(): string {
    const v = video.current!;
    const scale = Math.min(1, MAX_W / v.videoWidth);
    const c = document.createElement("canvas");
    c.width = Math.round(v.videoWidth * scale);
    c.height = Math.round(v.videoHeight * scale);
    c.getContext("2d")!.drawImage(v, 0, 0, c.width, c.height);
    const url = c.toDataURL("image/jpeg", 0.88);
    c.width = c.height = 0;
    return url;
  }

  async function run() {
    setRunning(true);
    const frames: string[] = [];
    for (let i = 0; i < steps.length; i++) {
      setStep(i);
      if (i === 0) {
        for (let n = 3; n > 0; n--) { setCount(n); await sleep(700); }
        setCount(0);
      } else {
        await sleep(steps[i].wait);
      }
      frames.push(grab());
    }
    stream.current?.getTracks().forEach((t) => t.stop());
    onFrames(frames);
  }

  if (error) {
    return (
      <div className="space-y-4 text-center">
        <p className="rounded-xl bg-bad/5 p-4 text-sm text-bad">{error}</p>
        <button className="btn-ghost w-full" onClick={onCancel}>Back</button>
      </div>
    );
  }

  const s = step >= 0 ? steps[step] : null;
  return (
    <div className="flex flex-col items-center">
      <div className="relative aspect-[3/4] w-full max-w-sm overflow-hidden rounded-[28px] bg-black">
        <video ref={video} playsInline muted className="h-full w-full -scale-x-100 object-cover" />
        {/* face guide */}
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="h-[58%] w-[62%] rounded-[50%] border-4 border-white/80 shadow-[0_0_0_9999px_rgba(0,0,0,0.35)]" />
        </div>
        {s?.arrow && (
          <div className={`absolute top-1/2 -translate-y-1/2 animate-pulse text-6xl text-white drop-shadow ${s.arrow === "left" ? "left-3" : "right-3"}`} aria-hidden>
            {s.arrow === "left" ? "←" : "→"}
          </div>
        )}
        {count > 0 && (
          <div className="absolute inset-0 flex items-center justify-center font-display text-8xl text-white drop-shadow" aria-hidden>{count}</div>
        )}
        {!ready && <div className="absolute inset-0 flex items-center justify-center text-white/80">Opening camera…</div>}
      </div>
      <p className="mt-5 min-h-14 text-center text-lg font-semibold" aria-live="assertive">
        {s ? s.prompt : liveness ? "We'll ask you to look straight, then turn your head slightly." : "Fit your face in the oval."}
      </p>
      {!running && (
        <div className="mt-2 grid w-full max-w-sm gap-2">
          <button className="btn-primary w-full" disabled={!ready} onClick={run}>Start</button>
          <button className="btn-ghost w-full" onClick={onCancel}>Back</button>
        </div>
      )}
    </div>
  );
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
