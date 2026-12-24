import { useState } from "react";
import { count, label, type Issue, type Report } from "./types";

const kindName = { phone: "Phone numbers", duplicate: "Duplicates", missing: "Missing values" };

type Props = {
  report: Report;
  included: number[];
  saving: boolean;
  error: string;
  onInclude: (row: number, include: boolean) => void;
  onImport: () => void;
};

export default function Check({ report, included, saving, error, onInclude, onImport }: Props) {
  const [kind, setKind] = useState<Issue["kind"] | "all">("all");
  const held = new Map(report.held.map((h) => [h.row, h.blocked]));
  const blocked = report.held.filter((h) => h.blocked).length;
  const undecided = report.held.length - blocked - included.length;
  const ready = report.row_count - report.held.length + included.length;

  const byRow = new Map<number, Issue[]>();
  for (const i of report.issues) byRow.set(i.row, [...(byRow.get(i.row) ?? []), i]);
  const list = [...byRow].filter(([, issues]) => kind === "all" || issues.some((i) => i.kind === kind)).sort(([a], [b]) => a - b);

  return (
    <>
      <h1 tabIndex={-1}>{report.total_issues ? "Check these rows" : "No problems found"}</h1>
      <p className="lead">
        {count(report.row_count, "row")} checked for bad phone numbers, duplicates and missing values. Your file isn&apos;t changed.
      </p>

      <div className={report.total_issues ? "split" : "solo"}>
        {report.total_issues > 0 && (
            <div>
              <div className="filters" role="group" aria-label="Filter problems">
                <button aria-pressed={kind === "all"} onClick={() => setKind("all")}>All {report.total_issues.toLocaleString()}</button>
                {(["phone", "duplicate", "missing"] as const).filter((k) => report.counts[k]).map((k) => (
                  <button key={k} aria-pressed={kind === k} onClick={() => setKind(k)}>{kindName[k]} {report.counts[k].toLocaleString()}</button>
                ))}
              </div>
              {report.total_issues > report.issues.length && (
                <p className="notice">Showing the first {report.issues.length.toLocaleString()} problems.</p>
              )}
              <ul className="problems">
                {list.map(([row, issues]) => (
                  <li key={row}>
                    <h2>Row {row}</h2>
                    <ul>
                      {issues.map((i, n) => (
                        <li key={n}>
                          {i.message}
                          <small>
                            {i.column ?? "Whole row"}{i.field && i.column !== label(i.field) && ` (${label(i.field)})`}
                            {i.value ? `: ${i.value}` : i.kind === "missing" ? ": empty" : ""}
                          </small>
                        </li>
                      ))}
                    </ul>
                    <div className="state">
                      {!held.has(row) ? <span className="settled">Will be imported</span> : held.get(row) ? <span className="error">Can&apos;t be imported</span> : (
                        <label className="tick">
                          <input type="checkbox" checked={included.includes(row)} disabled={saving} onChange={(e) => onInclude(row, e.target.checked)} />
                          Import anyway<span className="hidden"> row {row}</span>
                        </label>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}

        <aside aria-label="Import summary">
          <p className="total"><strong>{ready.toLocaleString()}</strong> of {count(report.row_count, "row")} ready</p>
          <div className="bar" aria-hidden="true">
            {([["ready", ready], ["undecided", undecided], ["blocked", blocked]] as const).map(([name, n]) => n > 0 && <i key={name} className={name} style={{ flexGrow: n }} />)}
          </div>
          <dl className="order">
            <div><dt>Ready to import</dt><dd>{ready.toLocaleString()}</dd></div>
            <div><dt>Left out unless you tick them</dt><dd>{undecided.toLocaleString()}</dd></div>
            <div><dt>Can&apos;t be imported</dt><dd>{blocked.toLocaleString()}</dd></div>
          </dl>
          {blocked > 0 && <small>These rows miss a required value. Fix them in your file, then upload it again.</small>}
          <button className="primary wide" disabled={saving || !ready} onClick={onImport}>{saving ? "Importing…" : `Import ${count(ready, "row")}`}</button>
          {error && <p className="error" role="alert">{error}</p>}
        </aside>
      </div>
    </>
  );
}
