"use client";

import { useEffect, useRef, useState } from "react";
import Check from "./Check";
import Columns from "./Columns";
import FileStep from "./FileStep";
import Imports from "./Imports";
import { count, type Changed, type Config, type History, type Import, type Mapping, type ProviderName, type Report, type Result, type Row } from "./types";

const API = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "production" ? "" : "http://localhost:8000");
type View = "file" | "columns" | "check" | "imports";

async function post<T>(url: string, body: FormData | undefined, problem: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API}${url}`, { method: "POST", body });
  } catch {
    throw new Error("The app's server isn't answering. Please try again.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw new Error(typeof data?.detail === "string" ? data.detail : problem);
  return data;
}

export default function Home() {
  const [view, setView] = useState<View>("file");
  const [config, setConfig] = useState<Config | null>(null);
  const [provider, setProvider] = useState<ProviderName>("rules");
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [report, setReport] = useState<Report | null>(null);
  const [included, setIncluded] = useState<number[]>([]);
  const [history, setHistory] = useState<History | null>(null);
  const [busy, setBusy] = useState<"" | "reading" | "checking" | "saving">("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const main = useRef<HTMLElement>(null);
  const shown = useRef<View>("file");

  async function loadHistory() {
    const res = await fetch(`${API}/api/imports`);
    if (res.ok) setHistory(await res.json());
  }

  useEffect(() => {
    fetch(`${API}/api/config`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setConfig)
      .then(() => loadHistory().catch(() => {}))
      .catch(() => setError("The app's server isn't answering. Reload the page to try again."));
  }, []);

  useEffect(() => {
    if (shown.current === view) return;
    shown.current = view;
    window.scrollTo(0, 0);
    main.current?.querySelector("h1")?.focus({ preventScroll: true }); // screen readers announce the new step
  }, [view]);

  function show(next: View) {
    setView(next);
    setError("");
    setMessage("");
  }

  async function run(what: typeof busy, job: () => Promise<void>) {
    setBusy(what);
    setError("");
    setMessage("");
    try {
      await job();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  function form(extra: Record<string, string>, from = file) {
    const body = new FormData();
    body.append("file", from!);
    for (const [k, v] of Object.entries(extra)) body.append(k, v);
    return body;
  }
  const mapping = () => JSON.stringify(Object.fromEntries(rows.flatMap((r) => (r.target ? [[r.column_id, r.target]] : []))));

  const send = (chosen: File) => run("reading", async () => {
    const data = await post<Result>("/api/mappings", form({ provider }, chosen), "The file could not be processed.");
    setFile(chosen);
    setResult(data);
    setRows(data.mappings.map((m: Mapping) => ({ ...m, approved: m.status === "ready", edited: false })));
    setReport(null);
    show("columns");
  });

  const trySample = () => run("reading", async () => {
    const res = await fetch("/sample-orders.csv");
    if (!res.ok) throw new Error("The sample file could not be loaded.");
    await send(new File([await res.blob()], "sample-orders.csv", { type: "text/csv" }));
  });

  function update(id: number, change: Partial<Row>) {
    setReport(null); // the old report no longer matches the columns
    setError("");
    setRows((all) => all.map((r) => (r.column_id === id ? { ...r, ...change } : r)));
  }

  const check = () => run("checking", async () => {
    setReport(await post<Report>("/api/checks", form({ mapping: mapping() }), "The data could not be checked."));
    setIncluded([]);
    show("check");
  });

  const importRows = () => run("saving", async () => {
    if (!file) return;
    if (config?.demo) {
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      const id = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
      if (history?.imports.some((i) => i.id === id && !i.undone_at)) {
        throw new Error("This file is already imported. Undo that import first to import it again.");
      }
    }
    const d = await post<Changed>("/api/imports", form({ mapping: mapping(), include_rows: JSON.stringify(included) }), "The rows could not be imported.");
    if (config?.demo) {
      // The online demo stores nothing on the server, so this list lives only in the open page.
      const entry = { id: d.id, filename: file.name, row_count: d.row_count, skipped_count: d.skipped_count, created_at: new Date().toISOString(), undone_at: null };
      setHistory((h) => ({ total_rows: (h?.total_rows ?? 0) + d.row_count, imports: [entry, ...(h?.imports ?? []).filter((i) => i.id !== d.id)] }));
    } else await loadHistory().catch(() => {});
    show("imports");
    setMessage(`Imported ${count(d.row_count, "row")} from ${file.name}.`);
  });

  const undo = (i: Import) => run("saving", async () => {
    let removed = i.row_count;
    if (config?.demo) {
      setHistory((h) => h && {
        total_rows: h.total_rows - i.row_count,
        imports: h.imports.map((x) => (x.id === i.id ? { ...x, undone_at: new Date().toISOString() } : x)),
      });
    } else {
      removed = (await post<Changed>(`/api/imports/${i.id}/undo`, undefined, "The import could not be undone.")).removed;
      await loadHistory().catch(() => {});
    }
    setMessage(`Undone. Removed ${count(removed, "row")}.`);
  });

  function download() {
    const data = {
      file: result?.filename,
      columns: rows.map((r) => ({ column: r.header, field: r.target, decided_by: r.edited ? "person" : r.source })),
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "column-mapping.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  const active = history?.imports.filter((i) => !i.undone_at).length ?? 0;
  const steps: [View, string, boolean][] = [["file", "File", true], ["columns", "Columns", !!result], ["check", "Check", !!report]];

  return (
    <div className="app">
      <header>
        <p className="name">Data Onboarding Agent</p>
        <nav aria-label="Steps">
          {steps.map(([id, name, open]) => (
            <button key={id} aria-current={view === id ? "step" : undefined} disabled={!open || !!busy} onClick={() => show(id)}>{name}</button>
          ))}
          <button className="aside" aria-current={view === "imports" ? "page" : undefined} disabled={!!busy} onClick={() => show("imports")}>
            Imports{active > 0 && ` (${active})`}
          </button>
        </nav>
      </header>
      <main ref={main}>
        {view === "file" && (
          <FileStep config={config} provider={provider} busy={busy === "reading"} error={error} onProvider={setProvider} onFile={send} onSample={trySample} />
        )}
        {view === "columns" && result && config && (
          <Columns config={config} result={result} rows={rows} checking={busy === "checking"} error={error} onChange={update} onDownload={download} onCheck={check} />
        )}
        {view === "check" && report && (
          <Check
            report={report}
            included={included}
            saving={busy === "saving"}
            error={error}
            onInclude={(row, include) => setIncluded((all) => (include ? [...all, row] : all.filter((x) => x !== row)))}
            onImport={importRows}
          />
        )}
        {view === "imports" && (
          <Imports config={config} history={history} saving={busy === "saving"} message={message} error={error} onUndo={undo} onNew={() => show("file")} />
        )}
      </main>
    </div>
  );
}
