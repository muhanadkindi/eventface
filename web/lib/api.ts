export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const res = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    ...rest,
    headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...headers },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (!res.ok) {
    let code = "error";
    let message = "Something went wrong. Please try again.";
    try {
      const b = await res.json();
      code = b.code || code;
      message = b.message || message;
    } catch {}
    throw new ApiError(res.status, code, message);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export type Stats = {
  uploading: number; queued: number; processing: number; done: number; failed: number;
  total: number; faces: number; open_removals: number;
};

export type EventT = {
  id: string; name: string; event_date: string | null; cover_url: string | null; has_pin: boolean;
  match_threshold: number; liveness_required: boolean; contact_email: string | null;
  expires_at: string; created_at: string | null; guest_url: string; stats?: Stats;
};

export type PhotoT = {
  id: string; filename: string; status: string; face_count: number | null; error: string | null;
  thumb_url: string | null; web_url: string | null;
  width: number | null; height: number | null;
  faces: { bbox: [number, number, number, number]; score: number }[];
};

export type MatchT = {
  photo_id: string; score: number; thumb_url: string; web_url: string; download_url: string;
  width: number | null; height: number | null;
};

export function formatDate(d: string | null) {
  if (!d) return "";
  return new Date(d.length === 10 ? d + "T12:00:00" : d).toLocaleDateString(undefined, {
    day: "numeric", month: "long", year: "numeric",
  });
}
