// Shapes the API returns. The studio ontology dict is open-ended, so only the parts the editor
// reads are typed; everything else passes through untouched when the model is saved.

export type Role = "fact" | "dimension" | "entity" | string;

export interface DataProperty {
  label?: string;
  source_column?: string;
  sql_type?: string;
  semantic_role?: string;
  description?: string;
  provenance?: string;
  [k: string]: unknown;
}

export interface OntoClass {
  label?: string;
  role?: Role;
  description?: string;
  synonyms?: string[];
  source_table?: string;
  source_fqn?: string;
  instance_count?: number;
  data_properties: Record<string, DataProperty>;
  [k: string]: unknown;
}

export interface ObjectProperty {
  label?: string;
  domain: string;
  range: string;
  cardinality?: string;
  inverse?: string;
  join?: { from?: string[]; to?: string[] };
  confidence?: number;
  provenance?: string;
  [k: string]: unknown;
}

export interface Suggestion {
  id: string;
  domain: string;
  range: string;
  from_cols?: string[];
  to_cols?: string[];
  confidence?: number;
  status?: string;
  evidence?: unknown;
  [k: string]: unknown;
}

export interface Metric {
  name: string;
  base_class?: string;
  sql?: string;
  description?: string;
  synonyms?: string[];
  provenance?: string;
  [k: string]: unknown;
}

export interface Onto {
  ontology: { name?: string; [k: string]: unknown };
  classes: Record<string, OntoClass>;
  object_properties?: Record<string, ObjectProperty>;
  suggested_relationships?: Suggestion[];
  metrics?: Metric[];
  layout?: Record<string, { x: number; y: number }>;
  [k: string]: unknown;
}

export interface Finding {
  severity: string;
  check: string;
  path: string;
  line?: number;
  message: string;
  hint?: string;
}

export interface Report {
  ok: boolean;
  headline: string;
  findings: Finding[];
}

export interface Job {
  id: number;
  kind: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  progress: number;
  message: string;
  error?: string;
  result?: any;
}

export interface Version {
  model: string;
  id: string;
  author: string;
  email: string;
  at: string;
  message: string;
  branch: string;
}

export interface Me {
  subject: string;
  email: string;
  name: string;
  roles: string[];
  method: string;
  can: Record<"view" | "edit" | "plan" | "deploy" | "admin", boolean>;
}

export interface Connection {
  id: number;
  name: string;
  kind: string;
  config: { host: string; warehouse_id?: string; http_path?: string };
  scan_auth: { mode: "user" | "service"; secret_ref?: string };
  deploy_auth: { mode: "user" | "service"; secret_ref?: string };
}

export interface PlanAction {
  op: "create" | "replace" | "set" | "drop" | "unchanged";
  kind: string;
  target: string;
  sql?: string;
  body?: string;
  reason?: string;
}

export interface PlanDoc {
  compiler: string;
  target: Record<string, unknown>;
  model: string;
  version: string;
  fingerprint: string;
  counts: Record<string, number>;
  notes: string[];
  loss: any;
  actions: PlanAction[];
}
