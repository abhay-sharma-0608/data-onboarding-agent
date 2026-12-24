export type ProviderName = "rules" | "gemini" | "ollama";
export type Config = {
  fields: { name: string; description: string; required: boolean }[];
  providers: Record<"gemini" | "ollama", { available: boolean; model: string }>;
  max_upload_mb: number;
  demo: boolean;
  online: boolean;
};
export type Mapping = {
  column_id: number;
  header: string;
  samples: string[];
  target: string | null;
  confidence: number;
  reason: string;
  source: ProviderName;
  status: "ready" | "review";
};
export type Row = Mapping & { approved: boolean; edited: boolean };
export type Result = {
  filename: string;
  row_count: number;
  notes: string[];
  mappings: Mapping[];
  ai: { provider: ProviderName; model: string | null; columns_sent: number; cached: boolean; seconds: number; error: string | null };
};
export type Issue = {
  row: number;
  kind: "phone" | "duplicate" | "missing";
  severity: "error" | "warning";
  field: string | null;
  column: string | null;
  value: string;
  message: string;
};
export type Report = {
  held: { row: number; blocked: boolean }[];
  row_count: number;
  counts: Record<Issue["kind"], number>;
  total_issues: number;
  issues: Issue[];
};
export type Import = {
  id: number | string;
  filename: string;
  row_count: number;
  skipped_count: number;
  created_at: string;
  undone_at: string | null;
};
export type History = { total_rows: number; imports: Import[] };
export type Changed = { id: number | string; row_count: number; skipped_count: number; removed: number };

export const label = (name: string) => name.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase()).replace("Gstin", "GSTIN").replace(/ id$/, " ID");
export const count = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
export const sourceName = { rules: "Rule", gemini: "Gemini", ollama: "Ollama" };
