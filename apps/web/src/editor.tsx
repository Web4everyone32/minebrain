import Editor, { DiffEditor, loader, type OnMount } from "@monaco-editor/react";
import * as monaco from "monaco-editor/esm/vs/editor/editor.api";
import EditorWorker from "monaco-editor/esm/vs/editor/editor.worker?worker";
import { useEffect, useRef } from "react";
import { api, type Result, type Target } from "./api";

// Bundle Monaco locally: nothing is loaded from a CDN.
(self as unknown as { MonacoEnvironment: monaco.Environment }).MonacoEnvironment = { getWorker: () => new EditorWorker() };
loader.config({ monaco });

let commandNames: string[] = [];

monaco.languages.register({ id: "mcfunction" });
monaco.languages.setMonarchTokensProvider("mcfunction", {
  tokenizer: {
    root: [
      [/^\s*#.*$/, "comment"],
      [/^\s*\/?[a-z-]+/, "keyword"],
      [/@[aenprs]/, "type"],
      [/[a-z0-9_.-]+:[a-z0-9_./-]+/, "string"],
      [/[~^]?-?\d+(\.\d+)?|[~^]/, "number"],
      [/\[|\]|\{|\}/, "delimiter"],
    ],
  },
});
monaco.languages.registerCompletionItemProvider("mcfunction", {
  provideCompletionItems(model, position) {
    const before = model.getLineContent(position.lineNumber).slice(0, position.column - 1);
    if (!/^\s*[a-z-]*$/.test(before)) return { suggestions: [] };
    const word = model.getWordUntilPosition(position);
    const range = new monaco.Range(position.lineNumber, word.startColumn, position.lineNumber, word.endColumn);
    return {
      suggestions: commandNames.map((c) => ({ label: c, insertText: c, range, kind: monaco.languages.CompletionItemKind.Keyword })),
    };
  },
});

const options = { minimap: { enabled: false }, fontSize: 13, scrollBeyondLastLine: false, automaticLayout: true };

/** mcfunction editor with inline validation against the selected version. */
export function CommandEditor({ target, value, onChange }: { target: Target; value: string; onChange: (v: string) => void }) {
  const model = useRef<monaco.editor.ITextModel | null>(null);
  const onMount: OnMount = (editor) => {
    model.current = editor.getModel();
  };

  useEffect(() => {
    commandNames = [];
    if (!target.version) return;
    api<string[]>(`/versions/${target.edition}/${encodeURIComponent(target.version)}/commands`)
      .then((c) => (commandNames = c))
      .catch(() => {});
  }, [target.edition, target.version]);

  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(async () => {
      const m = model.current;
      if (!m) return;
      const lines = value.split("\n").map((text, i) => ({ text: text.trim(), line: i + 1 }));
      const commands = lines.filter((l) => l.text && !l.text.startsWith("#"));
      let markers: monaco.editor.IMarkerData[] = [];
      if (commands.length && target.version) {
        try {
          const res = await api<Result>("/commands/validate", { ...target, commands: commands.map((c) => c.text), record: false });
          markers = (res.commands as { syntax_errors: string[]; registry_errors: string[]; schema_errors: string[] }[]).flatMap((c, i) =>
            [...c.syntax_errors, ...c.registry_errors, ...c.schema_errors].map((message) => ({
              message,
              severity: monaco.MarkerSeverity.Error,
              startLineNumber: commands[i].line,
              endLineNumber: commands[i].line,
              startColumn: 1,
              endColumn: m.getLineMaxColumn(commands[i].line),
            })),
          );
        } catch {
          markers = [];
        }
      }
      if (!cancelled && !m.isDisposed()) monaco.editor.setModelMarkers(m, "minebrain", markers);
    }, 500);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [value, target.edition, target.version]);

  return (
    <Editor height="220px" theme="vs-dark" language="mcfunction" options={options} value={value} onMount={onMount}
      onChange={(v) => onChange(v ?? "")} />
  );
}

export function TextView({ path, value }: { path: string; value: string }) {
  const language = path.endsWith(".mcfunction") ? "mcfunction" : "plaintext";
  return <Editor height="260px" theme="vs-dark" language={language} value={value} options={{ ...options, readOnly: true }} />;
}

export function Diff({ original, modified }: { original: string; modified: string }) {
  return <DiffEditor height="260px" theme="vs-dark" original={original} modified={modified} options={{ ...options, readOnly: true }} />;
}
