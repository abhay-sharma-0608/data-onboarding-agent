import { useRef, useState } from "react";
import { sourceName, type Config, type ProviderName } from "./types";

type Props = {
  config: Config | null;
  provider: ProviderName;
  busy: boolean;
  error: string;
  onProvider: (p: ProviderName) => void;
  onFile: (file: File) => void;
  onSample: () => void;
};

export default function FileStep({ config, provider, busy, error, onProvider, onFile, onSample }: Props) {
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const off = busy || !config;
  const choices = (["rules", "gemini", "ollama"] as const).filter((p) => p === "rules" || config?.providers[p].available);

  return (
    <div className="start">
      <div>
        <h1 tabIndex={-1}>Turn a messy sales sheet into clean orders</h1>
        <p className="lead">Clear columns are matched for you. You decide the rest before anything is imported.</p>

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
            if (dropped && !off) onFile(dropped);
          }}
        >
          <p aria-live="polite">
            <strong>{busy ? "Reading the file and matching columns…" : "Drop a spreadsheet here"}</strong>
            <small>CSV or .xlsx, up to {config?.max_upload_mb ?? 4} MB</small>
          </p>
          <div className="actions">
            <input
              ref={input}
              id="file"
              type="file"
              className="hidden"
              accept=".csv,.tsv,.xlsx"
              disabled={off}
              onChange={(e) => {
                const chosen = e.target.files?.[0];
                if (chosen) onFile(chosen);
                e.target.value = "";
              }}
            />
            <label htmlFor="file" className="button primary">Choose a file</label>
            <button onClick={onSample} disabled={off}>Try sample data</button>
          </div>
        </div>
        {error && <p className="error" role="alert">{error}</p>}

        {choices.length > 1 && (
          <fieldset disabled={busy}>
            <legend>Help with unclear columns</legend>
            {choices.map((p) => (
              <label key={p}>
                <input type="radio" name="provider" checked={provider === p} onChange={() => onProvider(p)} />
                <span>{p === "rules" ? "Rules only" : sourceName[p]}</span>
              </label>
            ))}
          </fieldset>
        )}
        {provider === "gemini" && (
          <p className="hint">
            Unclear column names and a few sample values go to Google, which may use free-tier data to improve its
            products. Numbers and emails are masked, but names are not. Use only sample or public data.
          </p>
        )}
        {config?.demo && <p className="hint">Online demo. Your file is checked and then forgotten. Please use sample data only.</p>}
        {config?.online && !config.demo && (
          <p className="hint">Only this browser can see your imports, and they are erased after a day. Please use sample data only.</p>
        )}
      </div>

      <figure>
        <figcaption>One row from the sample file</figcaption>
        <table className="sheet">
          <thead><tr><th>Mob No</th><th>Maal</th><th>Kitna</th><th>Amt</th></tr></thead>
          <tbody><tr><td>98111 12222</td><td>Sugar 1kg</td><td>25</td><td>1,125</td></tr></tbody>
        </table>
        <p className="becomes">becomes</p>
        <dl className="order">
          <div><dt>Phone</dt><dd>9811112222</dd></div>
          <div><dt>Product name</dt><dd>Sugar 1kg</dd></div>
          <div><dt>Quantity</dt><dd>25</dd></div>
          <div><dt>Total amount</dt><dd>1125</dd></div>
        </dl>
      </figure>
    </div>
  );
}
