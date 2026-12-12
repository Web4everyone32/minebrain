import type { Result } from "./api";

const tone: Record<string, string> = {
  passed: "text-emerald-400", succeeded: "text-emerald-400", verified: "text-emerald-400",
  failed: "text-red-400", rejected: "text-red-400", not_parsed: "text-red-400",
  inconclusive: "text-amber-400", partially_validated: "text-amber-400", static_validation_only: "text-amber-400",
};
export const Status = ({ s }: { s: string }) => <span className={`font-mono ${tone[s] ?? "text-zinc-400"}`}>{s}</span>;

/** Gate status, engine logs, behaviour checks, retry history and token use. */
export function ResultView({ result }: { result: Result }) {
  const final = result.final ?? result;
  return (
    <div className="space-y-3 text-sm">
      <p className="text-lg">
        <Status s={result.label} /> <span className="text-zinc-400">for {result.target}</span>
      </p>
      {result.message && <p>{result.message}</p>}
      {result.attempts?.map((a) => (
        <p key={a.attempt}>
          Attempt {a.attempt}: <Status s={a.label ?? "error"} /> <code>{a.commands?.join(" ; ") ?? a.error}</code>
        </p>
      ))}
      {final.gates && (
        <table className="w-full">
          <tbody>
            {final.gates.map((g) => (
              <tr key={g.gate}>
                <td className="font-mono text-xs">{g.gate.replaceAll("_", " ")}</td>
                <td><Status s={g.status} /></td>
                <td className="w-full break-words">{g.summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {final.issues?.filter((i) => i.severity === "error").map((i, n) => (
        <p key={n} className="text-red-400">{i.path}{i.line ? `:${i.line}` : ""} {i.message}</p>
      ))}
      {final.load?.errors.map((e, n) => <p key={n} className="font-mono text-xs break-all text-red-400">{e}</p>)}
      {final.runtime?.runs.map((r, n) => (
        <div key={n} className="font-mono text-xs">
          <Status s={r.status} /> {r.command}
          <div className="pl-4 text-zinc-500">{r.feedback.join(" | ")}</div>
        </div>
      ))}
      {final.behaviour?.map((t) => (
        <div key={t.name}>
          Test <code>{t.name}</code>: <Status s={t.status} /> {t.evidence.reason}
          <table className="w-full text-xs">
            <tbody>
              {t.evidence.after?.map((c, n) => (
                <tr key={n}>
                  <td>{c.description}</td>
                  <td>expected {String(c.expected)}</td>
                  <td className={c.actual === c.expected ? "text-emerald-400" : "text-red-400"}>actual {String(c.actual)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {result.trace && result.trace.length > 0 && (
        <p className="text-xs text-zinc-500">
          {result.trace.map((t) => `${t.agent} (${t.model}): ${t.input_tokens} in / ${t.output_tokens} out`).join("; ")}
        </p>
      )}
      {result.evidence_id && <p className="text-xs text-zinc-500">Evidence id {result.evidence_id}</p>}
    </div>
  );
}
