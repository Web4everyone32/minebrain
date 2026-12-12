import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, runJob, type Job, type Result, type Target } from "./api";
import { CommandEditor, Diff, TextView } from "./editor";
import { ResultView, Status } from "./ResultView";

type Version = { edition: string; version: string; support_state: string | null };
const TABS = ["Workspace", "Datapacks", "Knowledge", "Activity", "Projects"] as const;

/** Runs one async action at a time and keeps its progress, result and error. */
function useAction<T>() {
  const [state, set] = useState<{ busy?: string; value?: T; error?: string }>({});
  const run = useCallback(async (fn: (stage: (s: string) => void) => Promise<T>) => {
    set({ busy: "working" });
    try {
      set({ value: await fn((s) => set({ busy: s })) });
    } catch (e) {
      set({ error: (e as Error).message });
    }
  }, []);
  return { ...state, run };
}

const Feedback = ({ busy, error }: { busy?: string; error?: string }) => (
  <>
    {busy && <p className="text-sm text-zinc-400">Running: {busy}…</p>}
    {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
  </>
);

const Card = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="space-y-2 rounded-lg border border-zinc-800 p-3">
    <h2 className="font-semibold">{title}</h2>
    {children}
  </section>
);

function Workspace({ target, projects }: { target: Target; projects: string[] }) {
  const [request, setRequest] = useState("");
  const [provider, setProvider] = useState("claude");
  const [model, setModel] = useState("");
  const [project, setProject] = useState("");
  const [runtime, setRuntime] = useState(false);
  const [code, setCode] = useState("# one command per line\n");
  const [expect, setExpect] = useState({ kind: "", x: "0", y: "-55", z: "0", id: "minecraft:stone" });
  const action = useAction<Result>();
  const ready = Boolean(target.version) && !action.busy;
  const commands = code.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#"));
  const expectations = expect.kind
    ? [{ kind: expect.kind, x: Number(expect.x), y: Number(expect.y), z: Number(expect.z), id: expect.id }]
    : [];

  const generate = () =>
    action.run(async (stage) => {
      const result = await runJob("/commands/generate",
        { ...target, request, provider, model: model || null, project: project || null, runtime }, stage);
      const generated = result.commands as string[] | undefined;
      if (generated?.length) setCode(generated.join("\n"));
      return result;
    });

  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div className="space-y-3">
        <Card title="Describe what you want">
          <textarea className="w-full" rows={3} value={request} onChange={(e) => setRequest(e.target.value)}
            placeholder="Change the biome of the block at 5 -50 5 to desert without changing surrounding blocks" />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <select aria-label="Provider" value={provider} onChange={(e) => setProvider(e.target.value)}>
              {["claude", "openai", "gemini", "ollama", "lmstudio"].map((p) => <option key={p}>{p}</option>)}
            </select>
            <input aria-label="Model" placeholder="model (claude: default)" value={model} onChange={(e) => setModel(e.target.value)} />
            <select aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}>
              <option value="">no project</option>
              {projects.map((p) => <option key={p}>{p}</option>)}
            </select>
            <label><input type="checkbox" checked={runtime} onChange={(e) => setRuntime(e.target.checked)} /> run in sandbox</label>
            <button disabled={!ready || !request.trim()} onClick={generate}>Generate commands</button>
          </div>
        </Card>
        <Card title="Commands">
          <CommandEditor target={target} value={code} onChange={setCode} />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <select aria-label="Behaviour test" value={expect.kind} onChange={(e) => setExpect({ ...expect, kind: e.target.value })}>
              <option value="">no behaviour test</option>
              <option value="block_placed">block is placed</option>
              <option value="biome_change">biome changes, neighbours don't</option>
            </select>
            {expect.kind && (["x", "y", "z", "id"] as const).map((k) => (
              <input key={k} aria-label={k} className={k === "id" ? "w-48" : "w-16"} value={expect[k]}
                onChange={(e) => setExpect({ ...expect, [k]: e.target.value })} />
            ))}
          </div>
          <div className="flex gap-2">
            <button disabled={!ready || !commands.length}
              onClick={() => action.run(() => api<Result>("/commands/validate", { ...target, commands }))}>
              Validate (no server)
            </button>
            <button disabled={!ready || !commands.length}
              onClick={() => action.run((stage) => runJob("/commands/execute", { ...target, commands, expectations }, stage))}>
              Run and test in sandbox
            </button>
          </div>
        </Card>
      </div>
      <Card title="Result">
        <Feedback {...action} />
        {action.value ? <ResultView result={action.value} /> : <p className="text-sm text-zinc-500">No result yet.</p>}
      </Card>
    </div>
  );
}

const SPEC = `{
  "name": "demo",
  "namespace": "demo",
  "functions": { "start": ["setblock 0 -55 0 minecraft:gold_block"] },
  "load": []
}`;

function download(name: string, base64: string) {
  const a = document.createElement("a");
  a.href = `data:application/zip;base64,${base64}`;
  a.download = name;
  a.click();
}

function Datapacks({ target, versions }: { target: Target; versions: Version[] }) {
  const [spec, setSpec] = useState(SPEC);
  const [runtime, setRuntime] = useState(false);
  const [file, setFile] = useState("");
  const [to, setTo] = useState("");
  const build = useAction<Result>();
  const migration = useAction<{ changes: string[]; issues: { path: string; message: string; severity: string }[]; needs_manual_work: boolean; contents: Record<string, string>; zip_base64: string }>();
  const files = build.value?.files ?? {};
  const shown = file in files ? file : Object.keys(files)[0];

  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div className="space-y-3">
        <Card title="Datapack spec (JSON)">
          <textarea className="w-full font-mono" rows={12} value={spec} onChange={(e) => setSpec(e.target.value)} />
          <label className="mr-3 text-sm"><input type="checkbox" checked={runtime} onChange={(e) => setRuntime(e.target.checked)} /> load-test in sandbox</label>
          <button disabled={!target.version || Boolean(build.busy)}
            onClick={() => build.run((stage) => runJob("/datapacks/generate", { ...target, spec: JSON.parse(spec), runtime }, stage))}>
            Build and validate
          </button>
        </Card>
        {shown && (
          <Card title="Files">
            <div className="flex flex-wrap gap-2">
              {Object.keys(files).map((f) => (
                <button key={f} className={f === shown ? "" : "bg-zinc-800"} onClick={() => setFile(f)}>{f}</button>
              ))}
            </div>
            <TextView path={shown} value={files[shown]} />
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <button onClick={() => download(`pack-${target.version}.zip`, build.value!.zip_base64!)}>Download ZIP</button>
              <select aria-label="Migrate to" value={to} onChange={(e) => setTo(e.target.value)}>
                <option value="">migrate to…</option>
                {versions.filter((v) => v.edition === target.edition && v.version !== target.version).map((v) => <option key={v.version}>{v.version}</option>)}
              </select>
              <button disabled={!to} onClick={() => migration.run(() => api("/datapacks/migrate",
                { edition: target.edition, source_version: target.version, target_version: to, zip_base64: build.value!.zip_base64 }))}>
                Migrate
              </button>
            </div>
          </Card>
        )}
      </div>
      <div className="space-y-3">
        <Card title="Result">
          <Feedback {...build} />
          {build.value ? <ResultView result={build.value} /> : <p className="text-sm text-zinc-500">No result yet.</p>}
        </Card>
        {(migration.value || migration.error) && (
          <Card title="Migration">
            <Feedback {...migration} />
            {migration.value && (
              <>
                <p className="text-sm">{migration.value.needs_manual_work ? "Needs manual work." : "No errors found for the target version (not load-tested)."}</p>
                {migration.value.changes.map((c) => <p key={c} className="font-mono text-xs">{c}</p>)}
                {migration.value.issues.filter((i) => i.severity === "error").map((i, n) => <p key={n} className="text-xs text-red-400">{i.path}: {i.message}</p>)}
                <Diff original={files["pack.mcmeta"] ?? ""} modified={migration.value.contents["pack.mcmeta"] ?? ""} />
              </>
            )}
          </Card>
        )}
      </div>
    </div>
  );
}

type Search = { commands: string[]; registries: Record<string, string[]>; documentation: { results: string[]; url?: string; note?: string } };
type Compare = { commands: { added: string[]; removed: string[]; changed: string[] }; registry_ids: Record<string, { added: string[]; removed: string[] }> };

function Knowledge({ target, versions }: { target: Target; versions: Version[] }) {
  const [query, setQuery] = useState("");
  const [from, setFrom] = useState("");
  const search = useAction<Search>();
  const syntax = useAction<{ usage: string[]; command: string }>();
  const compare = useAction<Compare>();
  const base = `/versions/${target.edition}/${encodeURIComponent(target.version)}`;

  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <Card title="Search this version">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); search.run(() => api("/knowledge/search", { ...target, query })); }}>
          <input className="flex-1" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="command, block, biome…" />
          <button disabled={!target.version || !query.trim()}>Search</button>
        </form>
        <Feedback {...search} />
        <div className="flex flex-wrap gap-2">
          {search.value?.commands.map((c) => (
            <button key={c} className="bg-zinc-800" onClick={() => syntax.run(() => api(`${base}/commands/${c}`))}>/{c}</button>
          ))}
        </div>
        {syntax.value && <pre className="overflow-auto text-xs">{syntax.value.usage.join("\n")}</pre>}
        {search.value && Object.entries(search.value.registries).map(([reg, ids]) => (
          <p key={reg} className="text-xs"><b>{reg}</b>: {ids.join(", ")}</p>
        ))}
        {search.value?.documentation.note && <p className="text-xs text-zinc-500">{search.value.documentation.note}</p>}
        {search.value?.documentation.results.map((r, n) => <p key={n} className="text-xs">…{r}…</p>)}
      </Card>
      <Card title="Compare versions">
        <div className="flex gap-2">
          <select aria-label="Compare from" value={from} onChange={(e) => setFrom(e.target.value)}>
            <option value="">from…</option>
            {versions.filter((v) => v.edition === target.edition && v.version !== target.version).map((v) => <option key={v.version}>{v.version}</option>)}
          </select>
          <button disabled={!from || !target.version}
            onClick={() => compare.run(() => api(`/compare?${new URLSearchParams({ edition: target.edition, source: from, target: target.version })}`))}>
            Changes {from || "…"} → {target.version || "…"}
          </button>
        </div>
        <Feedback {...compare} />
        {compare.value && (
          <div className="max-h-96 space-y-1 overflow-auto text-xs">
            {(["added", "removed", "changed"] as const).map((k) => (
              <p key={k}><b>Commands {k}:</b> {compare.value!.commands[k].join(", ") || "none"}</p>
            ))}
            {Object.entries(compare.value.registry_ids).map(([reg, d]) => (
              <p key={reg}><b>{reg}</b> <span className="text-emerald-400">+{d.added.join(", ")}</span> <span className="text-red-400">{d.removed.length ? `-${d.removed.join(", ")}` : ""}</span></p>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

type Agents = { agents: { name: string; type: string; responsibility: string }[]; runtime: { backend: string | null } };
type Evidence = { id: string; kind: string; at: string; target: string; label: string };

function Activity() {
  const [data, setData] = useState<{ jobs: Job[]; agents?: Agents; evidence: Evidence[] }>({ jobs: [], evidence: [] });
  const [error, setError] = useState("");
  const picked = useAction<{ result: Result }>();
  useEffect(() => {
    const load = () =>
      Promise.all([api<Job[]>("/jobs"), api<Agents>("/agents/status"), api<Evidence[]>("/evidence")])
        .then(([jobs, agents, evidence]) => { setData({ jobs, agents, evidence }); setError(""); })
        .catch((e) => setError(e.message));
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div className="space-y-3">
        <Feedback error={error} />
        <Card title="Agents">
          <p className="text-xs text-zinc-500">Sandbox: {data.agents?.runtime.backend ?? "not permitted"}</p>
          <table className="w-full text-xs"><tbody>
            {data.agents?.agents.map((a) => <tr key={a.name}><td>{a.name}</td><td>{a.type}</td><td>{a.responsibility}</td></tr>)}
          </tbody></table>
        </Card>
        <Card title="Jobs since the server started">
          <table className="w-full text-xs"><tbody>
            {data.jobs.map((j) => <tr key={j.id}><td>{j.kind}</td><td><Status s={j.status} /></td><td>{j.events.at(-1)?.stage}</td><td>{j.seconds ?? ""}s</td><td>{j.error}</td></tr>)}
          </tbody></table>
        </Card>
        <Card title="Test history">
          <table className="w-full text-xs"><tbody>
            {data.evidence.map((e) => (
              <tr key={e.id} className="cursor-pointer hover:bg-zinc-900" onClick={() => picked.run(() => api(`/evidence/${e.id}`))}>
                <td>{e.at.slice(0, 19)}</td><td>{e.kind}</td><td>{e.target}</td><td><Status s={e.label ?? ""} /></td>
              </tr>
            ))}
          </tbody></table>
        </Card>
      </div>
      <Card title="Stored evidence">
        <Feedback {...picked} />
        {picked.value ? <ResultView result={picked.value.result} /> : <p className="text-sm text-zinc-500">Pick a row in Test history.</p>}
      </Card>
    </div>
  );
}

function Projects({ projects, reload }: { projects: string[]; reload: () => void }) {
  const [name, setName] = useState("");
  const create = useAction<unknown>();
  const memory = useAction<{ markdown: string }>();
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <Card title="Projects">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); create.run(async () => { await api("/projects", { name }); setName(""); reload(); return null; }); }}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="new-project" />
          <button disabled={!name}>Create</button>
        </form>
        <Feedback {...create} />
        <div className="flex flex-wrap gap-2">
          {projects.map((p) => <button key={p} className="bg-zinc-800" onClick={() => memory.run(() => api(`/projects/${p}`))}>{p}</button>)}
        </div>
      </Card>
      <Card title="Project memory">
        <Feedback {...memory} />
        <pre className="max-h-[32rem] overflow-auto text-xs whitespace-pre-wrap">{memory.value?.markdown ?? "Pick a project."}</pre>
      </Card>
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Workspace");
  const [versions, setVersions] = useState<Version[]>([]);
  const [projects, setProjects] = useState<string[]>([]);
  // Edition and version start empty: MineBrain never picks one for you.
  const [target, setTarget] = useState<Target>({ edition: "java", version: "" });
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<Version[]>("/versions").then((v) => { setVersions(v); setError(""); }).catch((e) => setError(e.message));
    api<{ name: string }[]>("/projects").then((p) => setProjects(p.map((x) => x.name))).catch(() => {});
  }, []);
  useEffect(load, [load]);

  return (
    <main className="mx-auto max-w-7xl space-y-3 p-3">
      <header className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-bold text-emerald-400">MineBrain</h1>
        <select aria-label="Edition" value={target.edition} onChange={(e) => setTarget({ edition: e.target.value, version: "" })}>
          <option value="java">Java Edition</option>
          <option value="bedrock" disabled>Bedrock (not implemented)</option>
        </select>
        <select aria-label="Exact version" value={target.version} onChange={(e) => setTarget({ ...target, version: e.target.value })}>
          <option value="">choose a version…</option>
          {versions.filter((v) => v.edition === target.edition).map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}
        </select>
        <nav className="flex gap-1">
          {TABS.map((t) => <button key={t} className={t === tab ? "" : "bg-zinc-800"} onClick={() => setTab(t)}>{t}</button>)}
        </nav>
        <input type="password" aria-label="API token" placeholder="API token (if set)" className="ml-auto"
          onChange={(e) => { sessionStorage.setItem("minebrain-token", e.target.value); load(); }} />
      </header>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      <div hidden={tab !== "Workspace"}><Workspace target={target} projects={projects} /></div>
      <div hidden={tab !== "Datapacks"}><Datapacks target={target} versions={versions} /></div>
      {tab === "Knowledge" && <Knowledge target={target} versions={versions} />}
      {tab === "Activity" && <Activity />}
      {tab === "Projects" && <Projects projects={projects} reload={load} />}
    </main>
  );
}
