import Link from "next/link";
import { Logo } from "@/components/ui";

export default function Home() {
  return (
    <main className="mx-auto flex min-h-dvh max-w-5xl flex-col px-6 py-8">
      <header className="flex items-center justify-between">
        <Logo />
        <Link href="/login" className="btn-ghost">Log in</Link>
      </header>
      <section className="grid flex-1 items-center gap-12 py-16 md:grid-cols-2">
        <div>
          <h1 className="font-display text-5xl leading-[1.05] tracking-tight md:text-6xl">
            Every guest gets their photos.
          </h1>
          <p className="mt-5 max-w-md text-lg text-muted">
            Upload the whole event once. Put a QR code on the tables. Guests take a selfie and see only the
            photos they&rsquo;re in, ready to download.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link href="/signup" className="btn-primary">Create a photographer account</Link>
            <Link href="/login" className="btn-ghost">I have an account</Link>
          </div>
        </div>
        <ol className="card divide-y divide-line">
          {[
            ["Upload", "Drop hundreds or thousands of photos. Faces are found in the background."],
            ["Share", "Print the event QR code or show it on a screen at the venue."],
            ["Find", "Guests scan, agree, take a live selfie, and download their photos."],
          ].map(([t, d], i) => (
            <li key={t} className="flex gap-4 p-6">
              <span className="font-display text-3xl text-accent">{i + 1}</span>
              <div>
                <p className="font-semibold">{t}</p>
                <p className="hint mt-1">{d}</p>
              </div>
            </li>
          ))}
        </ol>
      </section>
      <footer className="hint">Selfies are never stored. Events delete themselves after 90 days by default.</footer>
    </main>
  );
}
