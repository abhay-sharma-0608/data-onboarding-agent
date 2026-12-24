"use client";

import { useEffect, useRef, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "production" ? "" : "http://localhost:8000");

type ProviderName = "rules" | "gemini" | "ollama";
type Config = {
  fields: { name: string; description: string; required: boolean }[];
  providers: Record<"gemini" | "ollama", { available: boolean; model: string }>;
  max_upload_mb: number;
  demo: boolean;
  online: boolean;
};
type Mapping = {
  column_id: number;
  header: string;
  samples: string[];
  target: string | null;
  confidence: number;
  reason: string;
  source: ProviderName;
  status: "ready" | "review";
};
type Result = {
  filename: string;
  row_count: number;
  notes: string[];
  mappings: Mapping[];
  ai: { provider: ProviderName; model: string | null; columns_sent: number; cached: boolean; seconds: number; error: string | null };
};
type Issue = {
  row: number;
  kind: "phone" | "duplicate" | "missing";
  severity: "error" | "warning";
  field: string | null;
  column: string | null;
  value: string;
  message: string;
};
type History = {
  total_rows: number;
  imports: { id: number | string; filename: string; row_count: number; skipped_count: number; created_at: string; undone_at: string | null }[];
};
type Changed = { id: number | string; row_count: number; skipped_count: number; removed: number };
type Report = {
  held: { row: number; blocked: boolean }[];
  row_count: number;
  rows_with_errors: number;
  rows_with_warnings_only: number;
  counts: Record<Issue["kind"], number>;
  total_issues: number;
  issues: Issue[];
};
type Row = Mapping & { approved: boolean; edited: boolean };

const label = (name: string) => name.replaceAll("_", " ");
const kindName = { phone: "Phone numbers", duplicate: "Duplicates", missing: "Missing values" };
const sourceName = { rules: "Rule", gemini: "Gemini", ollama: "Ollama" };

export default function Home() {
  const [config, setConfig] = useState<Config | null>(null);
  const [provider, setProvider] = useState<ProviderName>("rules");
  const [result, setResult] = useState<Result | null>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState("");
  const [kind, setKind] = useState<Issue["kind"] | "all">("all");
  const [included, setIncluded] = useState<number[]>([]);
  const [history, setHistory] = useState<History | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState("");
  const [saveError, setSaveError] = useState("");
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function loadHistory() {
    const res = await fetch(`${API}/api/imports`);
    if (res.ok) setHistory(await res.json());
  }

  useEffect(() => {
    fetch(`${API}/api/config`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setConfig)
      .then(loadHistory)
      .catch(() => setError("The app's server isn't answering. Reload the page to try again."));
  }, []);

  function clearReport() {
    setReport(null);
    setCheckError("");
    setKind("all");
    setIncluded([]);
    setSaved("");
    setSaveError("");
  }

  const chosenMapping = () =>
    JSON.stringify(Object.fromEntries(rows.flatMap((r) => (r.target ? [[r.column_id, r.target]] : []))));

  async function change(url: string, body: FormData | undefined, message: (data: Changed) => string) {
    setSaving(true);
    setSaved("");
    setSaveError("");
    try {
      const res = await fetch(`${API}${url}`, { method: "POST", body });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) {
        throw new Error(typeof data?.detail === "string" ? data.detail : "The database could not be changed.");
      }
      setSaved(message(data));
      if (config?.demo) addDemoImport(data);
    } catch (e) {
      setSaveError(e instanceof TypeError ? "Can't reach the backend. Check that it is running." : (e as Error).message);
    } finally {
      if (!config?.demo) await loadHistory().catch(() => {});
      setSaving(false);
    }
  }

  // The online demo stores nothing on the server, so this list lives only in the open page.
  function addDemoImport(d: Changed) {
    const entry = { id: d.id, filename: file?.name ?? "file", row_count: d.row_count, skipped_count: d.skipped_count, created_at: new Date().toISOString(), undone_at: null };
    setHistory((h) => ({ total_rows: (h?.total_rows ?? 0) + d.row_count, imports: [entry, ...(h?.imports ?? []).filter((i) => i.id !== d.id)] }));
  }

  function undo(i: History["imports"][number]) {
    if (!config?.demo) {
      change(`/api/imports/${i.id}/undo`, undefined, (d) => `Undone. Removed ${d.removed.toLocaleString()} rows.`);
      return;
    }
    setHistory((h) => h && {
      total_rows: h.total_rows - i.row_count,
      imports: h.imports.map((x) => (x.id === i.id ? { ...x, undone_at: new Date().toISOString() } : x)),
    });
    setSaveError("");
    setSaved(`Undone. Removed ${i.row_count.toLocaleString()} rows.`);
  }

  async function importRows() {
    if (!file) return;
    if (config?.demo) {
      const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      const id = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
      if (history?.imports.some((i) => i.id === id && !i.undone_at)) {
        setSaved("");
        setSaveError("This file is already imported. Undo that import first to import it again.");
        return;
      }
    }
    const body = new FormData();
    body.append("file", file);
    body.append("mapping", chosenMapping());
    body.append("include_rows", JSON.stringify(included));
    change("/api/imports", body, (d) => `Imported ${d.row_count.toLocaleString()} rows.`);
  }

  async function check() {
    if (!file) return;
    clearReport();
    setChecking(true);
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("mapping", chosenMapping());
      const res = await fetch(`${API}/api/checks`, { method: "POST", body });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) {
        throw new Error(typeof data?.detail === "string" ? data.detail : "The data could not be checked.");
      }
      setReport(data);
    } catch (e) {
      setCheckError(e instanceof TypeError ? "Can't reach the backend. Check that it is running." : (e as Error).message);
    } finally {
      setChecking(false);
    }
  }

  async function send(file: File) {
    setBusy(true);
    setError("");
    setResult(null);
    setFile(file);
    clearReport();
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("provider", provider);
      const res = await fetch(`${API}/api/mappings`, { method: "POST", body });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) {
        throw new Error(typeof data?.detail === "string" ? data.detail : "The file could not be processed.");
      }
      setResult(data);
      setRows(data.mappings.map((m: Mapping) => ({ ...m, approved: m.status === "ready", edited: false })));
    } catch (e) {
      setError(e instanceof TypeError ? "Can't reach the backend. Check that it is running." : (e as Error).message);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  async function trySample() {
    const res = await fetch("/sample-orders.csv");
    await send(new File([await res.blob()], "sample-orders.csv", { type: "text/csv" }));
  }

  const update = (id: number, change: Partial<Row>) => {
    clearReport(); // the old report no longer matches the columns
    setRows((all) => all.map((r) => (r.column_id === id ? { ...r, ...change } : r)));
  };

  const choices = (["rules", "gemini", "ollama"] as const).filter((p) => p === "rules" || config?.providers[p].available);
  const targets = rows.flatMap((r) => (r.target ? [r.target] : []));
  const duplicates = new Set(targets.filter((t, i) => targets.indexOf(t) !== i));
  const missing = config?.fields.filter((f) => f.required && !targets.includes(f.name)) ?? [];
  const waiting = rows.filter((r) => !r.approved).length;
  const held = new Map(report?.held.map((h) => [h.row, h.blocked]));
  const toImport = report ? report.row_count - held.size + included.length : 0;
  const done = rows.length > 0 && !waiting && !missing.length && !duplicates.size;

  function download() {
    const mapping = {
      file: result?.filename,
      columns: rows.map((r) => ({ column: r.header, field: r.target, decided_by: r.edited ? "person" : r.source })),
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(mapping, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "column-mapping.json";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <main>
      <header>
        <h1>Data Onboarding Agent</h1>
        <p className="lead">
          Turn a messy sales sheet into clean orders. Clear columns are matched for you, and you approve the rest.
        </p>
      </header>

      <div
        className="drop"
        data-over={dragging}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          const dropped = e.dataTransfer.files[0];
          if (dropped && config && !busy) send(dropped);
        }}
      >
        <p><strong>Drop a spreadsheet here</strong></p>
        <small>CSV or .xlsx, up to {config?.max_upload_mb ?? 4} MB</small>
        <div className="actions">
          <input
            ref={input}
            id="file"
            type="file"
            className="hidden-input"
            accept=".csv,.tsv,.xlsx"
            disabled={busy || !config}
            onChange={(e) => e.target.files?.[0] && send(e.target.files[0])}
          />
          <label htmlFor="file" className="button primary">Choose a file</label>
          <button onClick={trySample} disabled={busy || !config}>Try sample data</button>
        </div>
      </div>

      {choices.length > 1 && (
        <fieldset disabled={busy}>
          <legend>Help with unclear columns</legend>
          {choices.map((p) => (
            <label key={p} className="option">
              <input type="radio" name="provider" checked={provider === p} onChange={() => setProvider(p)} />
              <span>{p === "rules" ? "Rules only" : sourceName[p]}</span>
            </label>
          ))}
        </fieldset>
      )}
      {config?.demo && <p className="hint">Online demo. Your file is checked and then forgotten. Please use sample data only.</p>}
      {config?.online && !config.demo && <p className="hint">Only this browser can see your imports, and they are erased after a day. Please use sample data only.</p>}
      {provider === "gemini" && (
        <p className="hint">
          Unclear column names and a few sample values go to Google, which may use free-tier data to improve its
          products. Numbers and emails are masked, but names are not. Use only sample or public data.
        </p>
      )}

      <div aria-live="polite">
        {busy && <p>Reading the file and matching columns…</p>}
        {error && <p className="error" role="alert">{error}</p>}
      </div>

      {result && config && (
        <section>
          <h2>{result.filename}</h2>
          <p>
            {result.row_count.toLocaleString()} rows, {rows.length} columns. {result.notes.join(" ")}
            {result.ai.cached && " AI answer reused from an earlier upload."}
            {result.ai.columns_sent > 0 && !result.ai.error &&
              ` ${result.ai.columns_sent} unclear columns checked by ${result.ai.model} in ${result.ai.seconds}s.`}
          </p>
          {result.ai.error && <p className="notice" role="alert">{result.ai.error}</p>}

          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Your column</th><th>Matches field</th><th>Why</th><th>Status</th></tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const clash = r.target !== null && duplicates.has(r.target);
                  return (
                    <tr key={r.column_id}>
                      <td><strong>{r.header}</strong><small>{r.samples.slice(0, 3).join(" · ") || "No values"}</small></td>
                      <td data-label="Field">
                        <select
                          aria-label={`Field for ${r.header}`}
                          aria-invalid={clash}
                          value={r.target ?? ""}
                          onChange={(e) => update(r.column_id, { target: e.target.value || null, approved: true, edited: true })}
                        >
                          <option value="">Don&apos;t import</option>
                          {config.fields.map((f) => (
                            <option key={f.name} value={f.name}>{label(f.name)}{f.required ? " (required)" : ""}</option>
                          ))}
                        </select>
                        {clash && <small className="bad">Another column uses this field.</small>}
                      </td>
                      <td data-label="Why">
                        {r.edited ? "Chosen by you." : r.reason}
                        {!r.edited && (
                          <small>{sourceName[r.source]}{r.target && `, ${Math.round(r.confidence * 100)}% confidence`}</small>
                        )}
                      </td>
                      <td data-label="Status">
                        {r.approved ? (
                          <span className="ok">{r.status === "ready" && !r.edited ? "Matched" : "Approved"}</span>
                        ) : (
                          <button onClick={() => update(r.column_id, { approved: true })}>
                            {r.target ? "Approve" : "Skip column"}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="footer">
            <p>
              {done ? "Every column is settled." : [
                waiting && `${waiting} to review`,
                missing.length && `required fields missing: ${missing.map((f) => label(f.name)).join(", ")}`,
                duplicates.size && `used twice: ${[...duplicates].map(label).join(", ")}`,
              ].filter(Boolean).join("; ")}
            </p>
            <div className="actions">
              <button disabled={!done || checking} onClick={download}>Download mapping</button>
              <button className="primary" disabled={!done || checking} onClick={check}>
                {checking ? "Checking…" : "Check data"}
              </button>
            </div>
          </div>
          {checkError && <p className="error" role="alert">{checkError}</p>}
          {report && (
            <div role="region" aria-label="Data check results">
              <h2>{report.total_issues ? "Problems to look at" : "No problems found"}</h2>
              <p role="status">
                {report.row_count.toLocaleString()} rows checked for bad phone numbers, duplicates and missing values.
                {report.total_issues > 0 &&
                  ` ${report.rows_with_errors} with errors, ${report.rows_with_warnings_only} with warnings only. Nothing was changed.`}
              </p>
              {report.total_issues > 0 && (
                <>
                  <div className="actions" role="group" aria-label="Filter problems">
                    <button aria-pressed={kind === "all"} onClick={() => setKind("all")}>All ({report.total_issues})</button>
                    {(["phone", "duplicate", "missing"] as const).map((k) => (
                      <button key={k} aria-pressed={kind === k} disabled={!report.counts[k]} onClick={() => setKind(k)}>
                        {kindName[k]} ({report.counts[k]})
                      </button>
                    ))}
                  </div>
                  {report.total_issues > report.issues.length && (
                    <p className="notice">Showing the first {report.issues.length.toLocaleString()} problems.</p>
                  )}
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr><th>Row in file</th><th>Column</th><th>Value</th><th>Problem</th><th>Level</th><th>Import row?</th></tr>
                      </thead>
                      <tbody>
                        {report.issues.filter((i) => kind === "all" || i.kind === kind).map((i, n) => (
                          <tr key={n}>
                            <td data-label="Row in file">{i.row}</td>
                            <td data-label="Column">{i.column ?? "Whole row"}{i.field && <small>{label(i.field)}</small>}</td>
                            <td data-label="Value">{i.value || (i.kind === "missing" ? "Empty" : "")}</td>
                            <td data-label="Problem">{i.message}</td>
                            <td data-label="Level" className={i.severity === "error" ? "bad" : ""}>{i.severity === "error" ? "Error" : "Warning"}</td>
                            <td data-label="Import row?">
                              {!held.has(i.row) ? "Yes" : held.get(i.row) ? "No, fix the file" : (
                                <label className="tick">
                                  <input
                                    type="checkbox"
                                    checked={included.includes(i.row)}
                                    disabled={saving}
                                    onChange={(e) =>
                                      setIncluded((all) => (e.target.checked ? [...all, i.row] : all.filter((x) => x !== i.row)))
                                    }
                                  />
                                  Include<span className="hidden-input"> row {i.row}</span>
                                </label>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
              <div className="footer">
                <p>
                  {toImport.toLocaleString()} rows will be imported and {(report.row_count - toImport).toLocaleString()} left out.
                </p>
                <button className="primary" disabled={saving || !toImport} onClick={importRows}>
                  {saving ? "Working…" : `Import ${toImport.toLocaleString()} rows`}
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      <div aria-live="polite">
        {saved && <p className="ok">{saved}</p>}
        {saveError && <p className="error" role="alert">{saveError}</p>}
      </div>
      {history && history.imports.length > 0 && (
        <section>
          <h2>Imports</h2>
          <p>{history.total_rows.toLocaleString()}{" "}
            {config?.demo ? "rows in this demo. Nothing is stored, so reloading the page clears the list." : config?.online ? "rows in your private list." : "rows in the database on this computer."}</p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>File</th><th>Imported</th><th>Left out</th><th>When</th><th>Undo</th></tr></thead>
              <tbody>
                {history.imports.map((i) => (
                  <tr key={i.id}>
                    <td>{i.filename}</td>
                    <td data-label="Imported">{i.row_count.toLocaleString()} rows</td>
                    <td data-label="Left out">{i.skipped_count.toLocaleString()} rows</td>
                    <td data-label="When">{new Date(i.created_at).toLocaleString()}</td>
                    <td data-label="Undo">
                      {i.undone_at ? "Undone" : (
                        <button
                          disabled={saving}
                          aria-label={`Undo import of ${i.filename}`}
                          onClick={() => undo(i)}
                        >
                          Undo
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  );
}
