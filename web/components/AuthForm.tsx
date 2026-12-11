"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { ErrorNote, Logo, Spinner } from "./ui";

export default function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api(`/api/auth/${mode}`, {
        method: "POST",
        json: { email: f.get("email"), password: f.get("password"), ...(mode === "signup" ? { name: f.get("name") } : {}) },
      });
      router.replace("/events");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong.");
      setBusy(false);
    }
  }

  const signup = mode === "signup";
  return (
    <main className="mx-auto flex min-h-dvh max-w-sm flex-col justify-center px-6 py-10">
      <Logo />
      <h1 className="mt-8 font-display text-3xl">{signup ? "Create your account" : "Welcome back"}</h1>
      <p className="hint mt-1">{signup ? "For photographers and hosts." : "Log in to manage your events."}</p>
      <form onSubmit={submit} className="mt-8 space-y-4">
        {signup && (
          <div>
            <label className="label" htmlFor="name">Name or studio</label>
            <input className="input" id="name" name="name" autoComplete="organization" />
          </div>
        )}
        <div>
          <label className="label" htmlFor="email">Email</label>
          <input className="input" id="email" name="email" type="email" required autoComplete="email" />
        </div>
        <div>
          <label className="label" htmlFor="password">Password</label>
          <input className="input" id="password" name="password" type="password" required minLength={signup ? 8 : 1}
            autoComplete={signup ? "new-password" : "current-password"} />
          {signup && <p className="hint mt-1.5">At least 8 characters.</p>}
        </div>
        <ErrorNote>{error}</ErrorNote>
        <button className="btn-primary w-full" disabled={busy}>
          {busy && <Spinner />} {signup ? "Create account" : "Log in"}
        </button>
      </form>
      <p className="hint mt-6">
        {signup ? "Already have an account? " : "New here? "}
        <Link className="font-semibold text-accent underline-offset-2 hover:underline" href={signup ? "/login" : "/signup"}>
          {signup ? "Log in" : "Create an account"}
        </Link>
      </p>
    </main>
  );
}
