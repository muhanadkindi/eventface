// Forwards /api/* to the FastAPI service at request time, so the admin cookie stays first-party
// and API_INTERNAL_URL can change without a rebuild (Docker, Vercel, anywhere).
import type { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const API = (process.env.API_INTERNAL_URL || "http://localhost:8000").replace(/\/$/, "");
const HOP = new Set(["host", "connection", "content-length", "transfer-encoding", "keep-alive", "upgrade"]);

async function proxy(req: NextRequest) {
  const url = new URL(req.url);
  const target = `${API}${url.pathname}${url.search}`;
  const headers = new Headers();
  req.headers.forEach((v, k) => {
    if (!HOP.has(k.toLowerCase())) headers.set(k, v);
  });
  const ip = req.headers.get("x-forwarded-for") || req.headers.get("x-real-ip");
  if (ip) headers.set("x-forwarded-for", ip.split(",")[0].trim());
  // never pass these through from the browser
  headers.delete("x-ef-client-ip");
  headers.delete("x-ef-proxy-secret");
  if (process.env.PROXY_SECRET) {
    headers.set("x-ef-proxy-secret", process.env.PROXY_SECRET);
    if (ip) headers.set("x-ef-client-ip", ip.split(",")[0].trim());
  }

  const hasBody = !["GET", "HEAD"].includes(req.method);
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: req.method,
      headers,
      body: hasBody ? req.body : undefined,
      redirect: "manual",
      cache: "no-store",
      // @ts-expect-error: required by Node fetch when streaming a request body
      duplex: "half",
    });
  } catch {
    return Response.json({ code: "api_down", message: "The server isn't reachable. Try again in a moment." }, { status: 502 });
  }
  const out = new Headers();
  upstream.headers.forEach((v, k) => {
    if (!HOP.has(k.toLowerCase()) && k.toLowerCase() !== "content-encoding") out.append(k, v);
  });
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export const GET = proxy;
export const POST = proxy;
export const PATCH = proxy;
export const PUT = proxy;
export const DELETE = proxy;
