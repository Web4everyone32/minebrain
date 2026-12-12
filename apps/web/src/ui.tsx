import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

/** True while any action runs, so no tab starts a second one on top of it. */
export const BusyContext = createContext(false);
export const TrackContext = createContext<(delta: number) => void>(() => {});

/** Runs one async action at a time and keeps its progress, result and error. */
export function useAction<T>() {
  const [state, set] = useState<{ busy?: string; value?: T; error?: string }>({});
  const track = useContext(TrackContext);
  const run = useCallback(async (fn: (stage: (s: string) => void) => Promise<T>) => {
    track(1);
    set({ busy: "working" });
    try {
      set({ value: await fn((s) => set({ busy: s })) });
    } catch (e) {
      set({ error: (e as Error).message });
    } finally {
      track(-1);
    }
  }, [track]);
  return { ...state, run };
}

// On narrow screens the result sits below the buttons, so bring progress into view.
const reveal = (el: HTMLElement | null) => el?.scrollIntoView({ block: "nearest" });

function Spinner({ stage }: { stage: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <p role="status" ref={reveal} className="flex items-center gap-2 text-sm text-zinc-300">
      <span aria-hidden className="size-3.5 animate-spin rounded-full border-2 border-zinc-600 border-t-emerald-400" />
      {stage}… <span className="text-zinc-500">{seconds}s</span>
    </p>
  );
}

export const Busy = ({ busy, error }: { busy?: string; error?: string }) => (
  <>
    {busy && <Spinner stage={busy} />}
    {error && <p role="alert" className="rounded-md border border-red-900 bg-red-950/50 p-2 text-sm break-words text-red-300">{error}</p>}
  </>
);

export const Card = ({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) => (
  <section className="min-w-0 space-y-2.5 overflow-x-auto rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
    <div>
      <h2 className="font-semibold">{title}</h2>
      {hint && <p className="text-xs text-zinc-500">{hint}</p>}
    </div>
    {children}
  </section>
);

export const Empty = ({ children }: { children: ReactNode }) => (
  <p className="rounded-lg border border-dashed border-zinc-800 p-6 text-center text-sm text-zinc-500">{children}</p>
);
