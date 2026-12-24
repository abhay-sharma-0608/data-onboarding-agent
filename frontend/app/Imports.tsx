import { count, type Config, type History, type Import } from "./types";

type Props = {
  config: Config | null;
  history: History | null;
  saving: boolean;
  message: string;
  error: string;
  onUndo: (i: Import) => void;
  onNew: () => void;
};

export default function Imports({ config, history, saving, message, error, onUndo, onNew }: Props) {
  const imports = history?.imports ?? [];
  const where = config?.demo ? "in this demo. Reloading the page clears the list."
    : config?.online ? "in your private list. Each import is erased after a day." : "in the database on this computer.";
  return (
    <>
      <div className="title">
        <h1 tabIndex={-1}>Imports</h1>
        <button onClick={onNew}>Import a file</button>
      </div>
      <p className="lead">{imports.length ? `${count(history!.total_rows, "row")} ${where}` : "Nothing has been imported yet."}</p>
      <div aria-live="polite">{message && <p className="notice">{message}</p>}</div>
      {error && <p className="error" role="alert">{error}</p>}
      {imports.length > 0 && (
        <ul className="imports">
          {imports.map((i) => (
            <li key={i.id} data-undone={!!i.undone_at}>
              <div>
                <strong>{i.filename}</strong>
                <small>{new Date(i.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</small>
              </div>
              <div>
                {count(i.row_count, "row")} {i.undone_at ? "removed" : "imported"}
                <small>{i.skipped_count ? `${i.skipped_count.toLocaleString()} left out` : "None left out"}</small>
              </div>
              <div className="state">
                {i.undone_at ? <span className="muted">Undone</span> : (
                  <button disabled={saving} aria-label={`Undo import of ${i.filename}`} onClick={() => onUndo(i)}>Undo</button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
