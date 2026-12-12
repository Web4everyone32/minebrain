import { useCallback, useContext, useEffect, useState } from "react";
import { api, KEY_PROVIDERS, providerKey, runJob, saveProviderKey, type Job, type Result, type Target } from "./api";
import { CommandEditor, Diff, TextView } from "./editor";
import { ResultView, Status } from "./ResultView";
import { Busy, BusyContext, Card, Empty, TrackContext, useAction } from "./ui";

type Version = { edition: string; version: string; support_state: string | null };
const TABS = ["Workspace", "Datapacks", "Knowledge", "Activity", "Projects"] as const;

const EXAMPLES = [
  "Put a gold block at 0 -55 0",
  "Change the biome at 5 -50 5 to desert, leaving neighbours unchanged",
  "Give every player a diamond",
];

const PROVIDER_NAMES = { claude: "Claude", openai: "ChatGPT (OpenAI)", gemini: "Gemini", ollama: "Ollama", lmstudio: "LM Studio" };

function parseSpec(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch (e) {
    throw new Error(`The spec is not valid JSON: ${(e as Error).message}`);
  }
}

function Workspace({ target, projects }: { target: Target; projects: string[] }) {
  const [request, setRequest] = useState("");
  const [provider, setProvider] = useState("claude");
  const [model, setModel] = useState("");
  const [project, setProject] = useState("");
  const [runtime, setRuntime] = useState(false);
  const [code, setCode] = useState("# one command per line\n");
  const [expect, setExpect] = useState({ kind: "", x: "0", y: "-55", z: "0", id: "minecraft:stone" });
  const action = useAction<Result>();
  const blocked = useContext(BusyContext);
  const ready = Boolean(target.version) && !blocked;
  const needsModel = provider !== "claude" && !model.trim();
  const commands = code.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#"));
  const expectations = expect.kind
    ? [{ kind: expect.kind, x: Number(expect.x), y: Number(expect.y), z: Number(expect.z), id: expect.id }]
    : [];

  const generate = () =>
    action.run(async (stage) => {
      const key = providerKey(provider);
      const result = await runJob("/commands/generate",
        { ...target, request, provider, model: model || null, project: project || null, runtime }, stage,
        key ? { "X-Provider-Key": key } : {});
      const generated = result.commands as string[] | undefined;
      if (generated?.length) setCode(generated.join("\n"));
      return result;
    });

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 lg:grid-cols-2">
      <div className="min-w-0 space-y-3">
        <Card title="Describe what you want" hint="An AI model proposes commands; the game data decides if they are valid.">
          <textarea aria-label="Request" className="w-full" rows={3} value={request} onChange={(e) => setRequest(e.target.value)}
            placeholder="Change the biome of the block at 5 -50 5 to desert without changing surrounding blocks" />
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLES.map((x) => (
              <button key={x} className="btn !rounded-full !px-2.5 !py-0.5 !text-xs !font-normal" onClick={() => setRequest(x)}>{x}</button>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <select aria-label="Provider" value={provider} onChange={(e) => setProvider(e.target.value)}>
              {Object.entries(PROVIDER_NAMES).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
            <input aria-label="Model" placeholder={provider === "claude" ? "model (optional)" : "model name (required)"} value={model} onChange={(e) => setModel(e.target.value)} />
            <select aria-label="Project" value={project} onChange={(e) => setProject(e.target.value)}>
              <option value="">no project</option>
              {projects.map((p) => <option key={p}>{p}</option>)}
            </select>
            <label><input type="checkbox" checked={runtime} onChange={(e) => setRuntime(e.target.checked)} /> run in sandbox</label>
            <button className="btn-primary ml-auto" disabled={!ready || !request.trim() || needsModel} onClick={generate}>Generate commands</button>
          </div>
          {(needsModel || KEY_PROVIDERS.some(([id]) => id === provider)) && (
            <p className="text-xs text-zinc-500">
              {needsModel && "Type the exact model name from your provider. "}
              {KEY_PROVIDERS.some(([id]) => id === provider) && "Add your API key under Settings, unless the server already has one."}
            </p>
          )}
        </Card>
        <Card title="Commands" hint="One per line. Errors are underlined as you type.">
          <CommandEditor target={target} value={code} onChange={setCode} />
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <select aria-label="Behaviour test" value={expect.kind} onChange={(e) => setExpect({ ...expect, kind: e.target.value })}>
              <option value="">no behaviour test</option>
              <option value="block_placed">block is placed</option>
              <option value="biome_change">biome changes, neighbours don't</option>
            </select>
            {expect.kind && (["x", "y", "z", "id"] as const).map((k) => (
              <label key={k} className="flex items-center gap-1 text-xs text-zinc-400">
                {k === "id" ? (expect.kind === "biome_change" ? "biome" : "block") : k}
                <input type={k === "id" ? "text" : "number"} className={k === "id" ? "w-48" : "w-20"} value={expect[k]}
                  onChange={(e) => setExpect({ ...expect, [k]: e.target.value })} />
              </label>
            ))}
          </div>
          <div className="flex flex-wrap justify-end gap-2">
            <button className="btn" disabled={!ready || !commands.length}
              onClick={() => action.run(() => api<Result>("/commands/validate", { ...target, commands }))}>
              Validate (no server)
            </button>
            <button className="btn-primary" disabled={!ready || !commands.length}
              onClick={() => action.run((stage) => runJob("/commands/execute", { ...target, commands, expectations }, stage))}>
              Run and test in sandbox
            </button>
          </div>
        </Card>
      </div>
      <Card title="Result">
        <Busy {...action} />
        {action.value ? <ResultView result={action.value} /> : !action.busy && !action.error && <Empty>{target.version ? "Validate or run your commands to see each check here." : "Choose an exact version at the top to start."}</Empty>}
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
  const blocked = useContext(BusyContext);
  const build = useAction<Result>();
  const migration = useAction<{ changes: string[]; issues: { path: string; message: string; severity: string }[]; needs_manual_work: boolean; contents: Record<string, string>; zip_base64: string }>();
  const files = build.value?.files ?? {};
  const shown = file in files ? file : Object.keys(files)[0];

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 lg:grid-cols-2">
      <div className="min-w-0 space-y-3">
        <Card title="Datapack spec (JSON)">
          <textarea aria-label="Datapack spec" spellCheck={false} className="w-full font-mono" rows={12} value={spec} onChange={(e) => setSpec(e.target.value)} />
          <label className="mr-3 text-sm"><input type="checkbox" checked={runtime} onChange={(e) => setRuntime(e.target.checked)} /> load-test in sandbox</label>
          <button className="btn-primary" disabled={!target.version || blocked}
            onClick={() => build.run((stage) => runJob("/datapacks/generate", { ...target, spec: parseSpec(spec), runtime }, stage))}>
            Build and validate
          </button>
        </Card>
        {shown && (
          <Card title="Files">
            <div className="flex flex-wrap gap-2">
              {Object.keys(files).map((f) => (
                <button key={f} className={`${f === shown ? "btn-primary" : "btn"} !font-mono !text-xs`} onClick={() => setFile(f)}>{f}</button>
              ))}
            </div>
            <TextView path={shown} value={files[shown]} />
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <button className="btn-primary" onClick={() => download(`pack-${target.version}.zip`, build.value!.zip_base64!)}>Download ZIP</button>
              <select aria-label="Migrate to" value={to} onChange={(e) => setTo(e.target.value)}>
                <option value="">migrate to…</option>
                {versions.filter((v) => v.edition === target.edition && v.version !== target.version).map((v) => <option key={v.version}>{v.version}</option>)}
              </select>
              <button className="btn" disabled={!to || blocked} onClick={() => migration.run(() => api("/datapacks/migrate",
                { edition: target.edition, source_version: target.version, target_version: to, zip_base64: build.value!.zip_base64 }))}>
                Migrate
              </button>
            </div>
          </Card>
        )}
      </div>
      <div className="min-w-0 space-y-3">
        <Card title="Result">
          <Busy {...build} />
          {build.value ? <ResultView result={build.value} /> : !build.busy && !build.error && <Empty>{target.version ? "Build the pack to validate its files." : "Choose an exact version at the top to start."}</Empty>}
        </Card>
        {(migration.value || migration.error) && (
          <Card title="Migration">
            <Busy {...migration} />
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
  const blocked = useContext(BusyContext);
  const base = `/versions/${target.edition}/${encodeURIComponent(target.version)}`;

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 lg:grid-cols-2">
      <Card title="Search this version">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); search.run(() => api("/knowledge/search", { ...target, query })); }}>
          <input aria-label="Search" className="min-w-0 flex-1" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="command, block, biome…" />
          <button className="btn-primary" disabled={!target.version || !query.trim() || blocked}>Search</button>
        </form>
        <Busy {...search} />
        <div className="flex flex-wrap gap-2">
          {search.value?.commands.map((c) => (
            <button key={c} className="btn !font-mono !text-xs" onClick={() => syntax.run(() => api(`${base}/commands/${c}`))}>/{c}</button>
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
          <button className="btn-primary" disabled={!from || !target.version || blocked}
            onClick={() => compare.run(() => api(`/compare?${new URLSearchParams({ edition: target.edition, source: from, target: target.version })}`))}>
            Changes {from || "…"} → {target.version || "…"}
          </button>
        </div>
        <Busy {...compare} />
        {compare.value && (
          <div className="max-h-96 space-y-1 overflow-auto text-xs">
            {(["added", "removed", "changed"] as const).map((k) => (
              <details key={k} open>
                <summary className="font-semibold">Commands {k} ({compare.value!.commands[k].length})</summary>
                <p className="pl-4 font-mono">{compare.value!.commands[k].join(", ") || "none"}</p>
              </details>
            ))}
            {Object.entries(compare.value.registry_ids).map(([reg, d]) => (
              <details key={reg}>
                <summary>{reg} <span className="text-emerald-400">+{d.added.length}</span> <span className="text-red-400">-{d.removed.length}</span></summary>
                <p className="pl-4 font-mono break-words text-emerald-400">{d.added.join(", ")}</p>
                <p className="pl-4 font-mono break-words text-red-400">{d.removed.join(", ")}</p>
              </details>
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
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 lg:grid-cols-2">
      <div className="min-w-0 space-y-3">
        <Busy error={error} />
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
              <tr key={e.id} className="hover:bg-zinc-900">
                <td><button className="!p-0 font-mono !text-xs whitespace-nowrap underline" onClick={() => picked.run(() => api(`/evidence/${e.id}`))}>{e.at.slice(5, 16).replace("T", " ")}</button></td><td>{e.kind}</td><td>{e.target}</td><td><Status s={e.label ?? ""} /></td>
              </tr>
            ))}
          </tbody></table>
        </Card>
      </div>
      <Card title="Stored evidence">
        <Busy {...picked} />
        {picked.value ? <ResultView result={picked.value.result} /> : <Empty>Pick a time in Test history to see its checks.</Empty>}
      </Card>
    </div>
  );
}

function Projects({ projects, reload }: { projects: string[]; reload: () => void }) {
  const [name, setName] = useState("");
  const create = useAction<unknown>();
  const memory = useAction<{ markdown: string }>();
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3 lg:grid-cols-2">
      <Card title="Projects">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); create.run(async () => { await api("/projects", { name }); setName(""); reload(); return null; }); }}>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="new-project" />
          <button className="btn-primary" disabled={!name}>Create</button>
        </form>
        <Busy {...create} />
        <div className="flex flex-wrap gap-2">
          {projects.map((p) => <button key={p} className="btn" onClick={() => memory.run(() => api(`/projects/${p}`))}>{p}</button>)}
        </div>
      </Card>
      <Card title="Project memory">
        <Busy {...memory} />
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
  const [running, setRunning] = useState(0);
  const track = useCallback((delta: number) => setRunning((n) => n + delta), []);

  const load = useCallback(() => {
    api<Version[]>("/versions").then((v) => { setVersions(v); setError(""); }).catch((e) => setError(e.message));
    api<{ name: string }[]>("/projects").then((p) => setProjects(p.map((x) => x.name))).catch(() => {});
  }, []);
  useEffect(load, [load]);
  const saveSettings = (form: HTMLFormElement) => {
    const data = new FormData(form);
    const token = data.get("token") as string;
    if (token) sessionStorage.setItem("minebrain-token", token);
    for (const [id] of KEY_PROVIDERS) saveProviderKey(id, (data.get(id) as string).trim());
    form.closest("details")!.open = false;
    load();
  };

  return (
    <BusyContext.Provider value={running > 0}>
      <TrackContext.Provider value={track}>
        <header className="sticky top-0 z-20 border-b border-zinc-800 bg-zinc-950/95 backdrop-blur">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-2 px-4 py-2">
            <h1 className="mr-2 text-lg font-bold text-emerald-400">MineBrain</h1>
            <select aria-label="Edition" value={target.edition} onChange={(e) => setTarget({ edition: e.target.value, version: "" })}>
              <option value="java">Java Edition</option>
              <option value="bedrock" disabled>Bedrock (not implemented)</option>
            </select>
            <select aria-label="Exact version" value={target.version} onChange={(e) => setTarget({ ...target, version: e.target.value })}
              className={target.version ? "" : "!border-amber-500 text-amber-300"}>
              <option value="">choose a version…</option>
              {versions.filter((v) => v.edition === target.edition).map((v) => <option key={v.version} value={v.version}>{v.version}</option>)}
            </select>
            <details className="relative ml-auto text-sm">
              <summary className="rounded-md px-2 py-1 text-zinc-400 hover:text-zinc-100">Settings</summary>
              <form className="absolute right-0 z-30 mt-2 w-72 space-y-2 rounded-lg border border-zinc-700 bg-zinc-900 p-3 shadow-xl"
                onSubmit={(e) => { e.preventDefault(); saveSettings(e.currentTarget); }}>
                {KEY_PROVIDERS.map(([id, label]) => (
                  <label key={id} className="block text-xs text-zinc-400">{label}
                    <input name={id} type="password" autoComplete="off" spellCheck={false} defaultValue={providerKey(id)} className="mt-1 w-full !bg-zinc-950" />
                  </label>
                ))}
                <p className="text-xs text-zinc-500">Kept in this browser tab only, sent to your local server when you generate, and never saved to disk. Clear a field and save to remove it.</p>
                <label className="block text-xs text-zinc-400">API token, only if the server requires one
                  <input name="token" type="password" autoComplete="off" className="mt-1 w-full !bg-zinc-950" />
                </label>
                <button className="btn">Save</button>
              </form>
            </details>
          </div>
          <nav role="tablist" className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 [scrollbar-width:none]">
            {TABS.map((t) => (
              <button key={t} role="tab" aria-selected={t === tab} onClick={() => setTab(t)}
                className={`!rounded-none !px-2 border-b-2 sm:!px-3 ${t === tab ? "border-emerald-400 text-zinc-50" : "border-transparent text-zinc-400 hover:text-zinc-100"}`}>
                {t}
              </button>
            ))}
          </nav>
        </header>
        <main className="mx-auto max-w-7xl space-y-3 p-4">
          {error && <p role="alert" className="rounded-md border border-red-900 bg-red-950/50 p-2 text-sm text-red-300">Could not reach MineBrain: {error}</p>}
          {!target.version && !error && (tab === "Workspace" || tab === "Datapacks" || tab === "Knowledge") && (
            <p className="rounded-md border border-amber-900 bg-amber-950/40 p-2 text-sm text-amber-200">
              {versions.length ? "Choose an exact version to start. MineBrain never picks one for you." : "No versions are ingested yet. Run the ingest command from the README first."}
            </p>
          )}
          <div hidden={tab !== "Workspace"}><Workspace target={target} projects={projects} /></div>
          <div hidden={tab !== "Datapacks"}><Datapacks target={target} versions={versions} /></div>
          {tab === "Knowledge" && <Knowledge target={target} versions={versions} />}
          {tab === "Activity" && <Activity />}
          {tab === "Projects" && <Projects projects={projects} reload={load} />}
        </main>
      </TrackContext.Provider>
    </BusyContext.Provider>
  );
}
