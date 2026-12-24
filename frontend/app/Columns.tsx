import { count, label, sourceName, type Config, type Result, type Row } from "./types";

type Props = {
  config: Config;
  result: Result;
  rows: Row[];
  checking: boolean;
  error: string;
  onChange: (id: number, change: Partial<Row>) => void;
  onDownload: () => void;
  onCheck: () => void;
};

export default function Columns({ config, result, rows, checking, error, onChange, onDownload, onCheck }: Props) {
  const targets = rows.flatMap((r) => (r.target ? [r.target] : []));
  const twice = new Set(targets.filter((t, i) => targets.indexOf(t) !== i));
  const missing = config.fields.filter((f) => f.required && !targets.includes(f.name));
  const waiting = rows.filter((r) => !r.approved).length;
  const done = !waiting && !missing.length && !twice.size;
  const shown = config.fields.filter((f) => f.required || targets.includes(f.name));
  const unused = config.fields.filter((f) => !shown.includes(f));
  const groups = [
    { title: "Needs your decision", rows: rows.filter((r) => r.status === "review") },
    { title: "Matched for you", rows: rows.filter((r) => r.status === "ready") },
  ].filter((g) => g.rows.length);
  const { ai } = result;

  return (
    <>
      <h1 tabIndex={-1}>Match the columns</h1>
      <p className="lead">
        <span className="file">{result.filename}</span> has {count(result.row_count, "row")} and {count(rows.length, "column")}. {result.notes.join(" ")}
        {ai.cached && " AI answer reused from an earlier upload."}
        {ai.columns_sent > 0 && !ai.error && ` ${count(ai.columns_sent, "unclear column")} checked by ${ai.model} in ${ai.seconds}s.`}
      </p>
      {ai.error && <p className="notice" role="alert">{ai.error}</p>}

      <div className="split">
        <div>
          {groups.map((g) => (
            <section key={g.title}>
              <h2>{g.title}</h2>
              <ul className="columns">
                {g.rows.map((r) => {
                  const clash = r.target !== null && twice.has(r.target);
                  return (
                    <li key={r.column_id} data-waiting={!r.approved}>
                      <div className="source">
                        <strong>{r.header}</strong>
                        <small>{r.samples.slice(0, 3).join(" · ") || "No values"}</small>
                      </div>
                      <div>
                        <select
                          aria-label={`Field for ${r.header}`}
                          aria-invalid={clash}
                          value={r.target ?? ""}
                          onChange={(e) => onChange(r.column_id, { target: e.target.value || null, approved: true, edited: true })}
                        >
                          <option value="">Don&apos;t import</option>
                          {config.fields.map((f) => (
                            <option key={f.name} value={f.name}>{label(f.name)}{f.required ? " (required)" : ""}</option>
                          ))}
                        </select>
                        {clash ? <small className="error">Another column uses this field.</small> : (
                          <small>
                            {r.edited ? "Chosen by you." : r.reason}
                            {!r.edited && r.source !== "rules" && ` ${sourceName[r.source]}, ${Math.round(r.confidence * 100)}% confidence.`}
                          </small>
                        )}
                      </div>
                      <div className="state">
                        {r.approved ? <span className="settled">{r.target ? "Matched" : "Skipped"}</span> : (
                          <button
                            aria-label={r.target ? `Approve ${label(r.target)} for ${r.header}` : `Skip ${r.header}`}
                            onClick={() => onChange(r.column_id, { approved: true })}
                          >
                            {r.target ? "Approve" : "Skip"}
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
        </div>

        <aside aria-label="Your clean order">
          <h2>Your clean order</h2>
          <p role="status">
            {done ? "Every column is settled." : [
              waiting && `${count(waiting, "column")} left to decide.`,
              missing.length && `Still needed: ${missing.map((f) => label(f.name)).join(", ")}.`,
              twice.size && `Used twice: ${[...twice].map(label).join(", ")}.`,
            ].filter(Boolean).join(" ")}
          </p>
          <button className="primary wide" disabled={!done || checking} onClick={onCheck}>{checking ? "Checking…" : "Check the data"}</button>
          <button className="quiet wide" disabled={!done} onClick={onDownload}>Download this mapping</button>
          {error && <p className="error" role="alert">{error}</p>}
          <dl className="order">
            {shown.map((f) => {
              const from = rows.filter((r) => r.target === f.name);
              return (
                <div key={f.name}>
                  <dt>{label(f.name)}</dt>
                  <dd className={from.length === 1 ? (from[0].approved ? "" : "muted") : "error"}>
                    {from.length ? from.map((r) => r.header).join(" and ") : "Needed"}
                  </dd>
                </div>
              );
            })}
          </dl>
          {unused.length > 0 && <small>Optional and not used: {unused.map((f) => label(f.name)).join(", ")}</small>}
        </aside>
      </div>
    </>
  );
}
