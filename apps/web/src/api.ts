export type Gate = { gate: string; status: string; summary: string };
export type CommandResult = { command: string; syntax_errors: string[]; registry_errors: string[]; schema_errors: string[] };
export type Check = { description: string; expected: boolean; actual: boolean | null; condition: string };
export type Result = {
  target: string;
  label: string;
  message?: string;
  gates?: Gate[];
  commands?: CommandResult[] | string[];
  runtime?: { runs: { command: string; status: string; feedback: string[] }[] } | null;
  behaviour?: { name: string; status: string; evidence: { after?: Check[]; reason?: string } }[];
  attempts?: { attempt: number; label?: string; error?: string; commands?: string[] }[];
  trace?: { agent: string; model: string; input_tokens: number; output_tokens: number }[];
  issues?: { path: string; line: number | null; message: string; severity: string }[];
  load?: { errors: string[] } | null;
  files?: Record<string, string>;
  zip_base64?: string;
  final?: Result | null;
  evidence_id?: string;
};
export type Job = { id: string; kind: string; status: string; error: string | null; seconds: number | null; result?: Result; events: { stage: string }[] };
export type Target = { edition: string; version: string };

export async function api<T>(path: string, body?: unknown, extra: Record<string, string> = {}): Promise<T> {
  const token = sessionStorage.getItem("minebrain-token");
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...extra,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `${res.status} ${res.statusText}`);
  return data as T;
}

/** Providers that take an API key. Keys live in this browser tab only (sessionStorage). */
export const KEY_PROVIDERS = [
  ["openai", "ChatGPT (OpenAI) API key"],
  ["gemini", "Gemini API key"],
  ["claude", "Claude API key"],
] as const;
export const providerKey = (provider: string) => sessionStorage.getItem(`minebrain-key-${provider}`) ?? "";
export const saveProviderKey = (provider: string, key: string) =>
  key ? sessionStorage.setItem(`minebrain-key-${provider}`, key) : sessionStorage.removeItem(`minebrain-key-${provider}`);

/** Start a slow operation and poll its job until it finishes. */
export async function runJob(path: string, body: unknown, onStage: (s: string) => void,
  headers: Record<string, string> = {}): Promise<Result> {
  const { job_id } = await api<{ job_id: string }>(path, body, headers);
  for (;;) {
    const job = await api<Job>(`/jobs/${job_id}`);
    onStage(job.events.at(-1)?.stage ?? job.status);
    if (job.status === "done") return job.result!;
    if (job.status === "error") throw new Error(job.error ?? "job failed");
    await new Promise((r) => setTimeout(r, 1000));
  }
}
