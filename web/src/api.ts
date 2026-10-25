// Server API client.

export async function api<T = any>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const opts: RequestInit = { ...init };
  if (init?.json !== undefined) {
    opts.method = opts.method ?? "POST";
    opts.headers = { "Content-Type": "application/json", ...(opts.headers ?? {}) };
    opts.body = JSON.stringify(init.json);
  }
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = j.detail ?? JSON.stringify(j);
    } catch {
      /* ignore */
    }
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") ?? "";
  return (ct.includes("json") ? r.json() : (r as unknown)) as T;
}

/** POST a file as multipart form data (extra string fields allowed). */
export async function upload<T = any>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> {
  const fd = new FormData();
  fd.append("file", file, file.name);
  for (const [k, v] of Object.entries(fields)) fd.append(k, v);
  return api<T>(path, { method: "POST", body: fd });
}

export interface JobEvent {
  type: string;
  seq: number;
  [k: string]: any;
}

/** Follow a job's events (SSE, falling back to polling). Returns a stop function. */
export function followJob(id: string, onEvent: (e: JobEvent) => void): () => void {
  let stopped = false;
  let last = -1;
  let es: EventSource | null = null;
  const poll = async () => {
    while (!stopped) {
      try {
        const r = await api<{ job: any; events: JobEvent[] }>(`/api/jobs/${id}?after=${last}`);
        for (const e of r.events) {
          last = e.seq;
          onEvent(e);
          if (["done", "error", "cancelled"].includes(e.type)) return;
        }
      } catch {
        /* retry */
      }
      await new Promise((res) => setTimeout(res, 600));
    }
  };
  if ("EventSource" in window) {
    es = new EventSource(`/api/jobs/${id}/events`);
    es.onmessage = (m) => {
      const e = JSON.parse(m.data) as JobEvent;
      last = e.seq;
      onEvent(e);
      if (["done", "error", "cancelled"].includes(e.type)) es?.close();
    };
    es.onerror = () => {
      es?.close();
      es = null;
      if (!stopped) poll();
    };
  } else {
    poll();
  }
  return () => {
    stopped = true;
    es?.close();
  };
}
