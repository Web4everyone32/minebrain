import type { Result } from "./api";

const tone: Record<string, string> = {
  passed: "text-emerald-400", succeeded: "text-emerald-400", verified: "text-emerald-400",
  failed: "text-red-400", error: "text-red-400", rejected: "text-red-400", not_parsed: "text-red-400",
  inconclusive: "text-amber-400", partially_validated: "text-amber-400", static_validation_only: "text-amber-400",
};
export const Status = ({ s }: { s: string }) => <span className={`font-mono ${tone[s] ?? "text-zinc-400"}`}>{s}</span>;

// Plain-language reading of each label. The raw label is always shown beside it.
const verdict: Record<string, [string, string]> = {
  verified: ["Ran in the game, passed its behaviour test and was re-checked.", "border-emerald-700 bg-emerald-950/40"],
  partially_validated: ["Parsed or ran, but not everything was proven.", "border-amber-700 bg-amber-950/40"],
  static_validation_only: ["Valid for this version's syntax and registries. Nothing was run.", "border-amber-700 bg-amber-950/40"],
  rejected: ["A check failed. Do not use this as is.", "border-red-800 bg-red-950/40"],
  error: ["The request could not be completed. Nothing was verified.", "border-red-800 bg-red-950/40"],
  clarification_needed: ["The request is missing information. Add it and try again.", "border-amber-700 bg-amber-950/40"],
};
const icon: Record<string, string> = { passed: "✓", failed: "✕" };
const gateName = (g: string) => {
  const [id, ...words] = g.split("_");
  return `${id} ${words.join(" ")}`;
};

/** Verdict, gate status, behaviour checks, engine log, retry history and token use. */
export function ResultView({ result }: { result: Result }) {
  const final = result.final ?? result;
  const [meaning, frame] = verdict[result.label] ?? ["", "border-zinc-700"];
  const failure = final.gates?.find((g) => g.status === "failed");
  const errors = final.issues?.filter((i) => i.severity === "error") ?? [];
  return (
    <div className="space-y-3 text-sm">
      <div className={`rounded-lg border p-3 ${frame}`}>
        <p className="text-lg font-semibold">
          <Status s={result.label} /> <span className="text-sm font-normal text-zinc-400">for {result.target}</span>
        </p>
        <p>{meaning}</p>
        {failure && <p className="mt-1 break-words text-red-300">{gateName(failure.gate)}: {failure.summary}</p>}
        {result.message && <p className="mt-1">{result.message}</p>}
      </div>
      {result.attempts?.map((a) => (
        <p key={a.attempt}>
          Attempt {a.attempt}: <Status s={a.label ?? "error"} /> <code className="break-all">{a.commands?.join(" ; ") ?? a.error}</code>
        </p>
      ))}
      {final.gates && (
        <ul className="divide-y divide-zinc-800 rounded-lg border border-zinc-800">
          {final.gates.map((g) => (
            <li key={g.gate} className="flex gap-2 px-2 py-1.5">
              <span aria-hidden className={g.status === "passed" ? "text-emerald-400" : g.status === "failed" ? "text-red-400" : "text-zinc-500"}>
                {icon[g.status] ?? "–"}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex justify-between gap-2"><span>{gateName(g.gate)}</span><span className="text-xs"><Status s={g.status} /></span></div>
                <p className="break-words text-xs text-zinc-400">{g.summary}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
      {errors.map((i, n) => <p key={n} className="text-red-400">{i.path}{i.line ? `:${i.line}` : ""} {i.message}</p>)}
      {final.load?.errors.map((e, n) => <p key={n} className="font-mono text-xs break-all text-red-400">{e}</p>)}
      {final.behaviour?.map((t) => (
        <div key={t.name}>
          Behaviour test <code>{t.name}</code>: <Status s={t.status} /> {t.evidence.reason}
          <table className="w-full text-xs">
            <thead className="text-zinc-500"><tr><th>Check</th><th>Expected</th><th>Actual</th></tr></thead>
            <tbody>
              {t.evidence.after?.map((c, n) => (
                <tr key={n}>
                  <td>{c.description}</td>
                  <td>{String(c.expected)}</td>
                  <td className={c.actual === c.expected ? "text-emerald-400" : "text-red-400"}>{String(c.actual)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {final.runtime && final.runtime.runs.length > 0 && (
        <details open={final.runtime.runs.some((r) => r.status !== "succeeded")}>
          <summary>Game server log ({final.runtime.runs.length})</summary>
          {final.runtime.runs.map((r, n) => (
            <div key={n} className="mt-1 font-mono text-xs break-all">
              <Status s={r.status} /> {r.command}
              <div className="pl-4 text-zinc-500">{r.feedback.join(" | ")}</div>
            </div>
          ))}
        </details>
      )}
      {result.trace && result.trace.length > 0 && (
        <p className="text-xs text-zinc-500">
          {result.trace.map((t) => `${t.agent} (${t.model}): ${t.input_tokens} in / ${t.output_tokens} out`).join("; ")}
        </p>
      )}
      {result.evidence_id && <p className="text-xs text-zinc-500">Evidence id <code className="select-all">{result.evidence_id}</code></p>}
    </div>
  );
}
