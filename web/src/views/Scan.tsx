import { useEffect, useRef, useState } from "react";
import { api, enc, post, waitForJob } from "../api";
import type { Connection, Job, Onto } from "../types";

type Source = "connection" | "file" | "ossie";

function readBase64(f: File): Promise<string> {
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => rej(r.error);
    r.readAsDataURL(f);
  });
}

export default function Scan({ onDraft }: { onDraft: (name: string, onto: Onto) => void }) {
  const [source, setSource] = useState<Source>("connection");
  const [conns, setConns] = useState<Connection[]>([]);
  const [cid, setCid] = useState<number | null>(null);
  const [catalogs, setCatalogs] = useState<string[]>([]);
  const [catalog, setCatalog] = useState("");
  const [schemas, setSchemas] = useState<string[]>([]);
  const [schema, setSchema] = useState("");
  const [tables, setTables] = useState<{ full_name: string; name: string; type: string }[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [dialect, setDialect] = useState("auto");
  const [name, setName] = useState("");
  const [opts, setOpts] = useState({ profile: true, verify_joins: true, lineage: true, query_history: true, threshold: 0.75 });
  const [job, setJob] = useState<Job | null>(null);
  const [err, setErr] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const busy = useRef(false);

  useEffect(() => {
    api<Connection[]>("/api/connections").then((c) => {
      setConns(c);
      if (c[0]) setCid(c[0].id);
    }).catch((e) => setErr(e.message));
  }, []);

  const browse = async <T,>(path: string, set: (v: T) => void) => {
    setErr("");
    try { set(await api<T>(path)); } catch (e) { setErr((e as Error).message); }
  };

  const start = async () => {
    if (busy.current) return;
    busy.current = true;
    setErr(""); setWarnings([]);
    try {
      let body: unknown;
      if (source === "ossie") {
        if (!file) throw new Error("Pick an Ossie file.");
        const r = await post<{ onto: Onto }>("/api/import/ossie", { text: await file.text(), file_name: file.name });
        onDraft(name || file.name.replace(/\..*$/, ""), r.onto);
        return;
      }
      if (source === "file") {
        if (!file) throw new Error("Pick a SQLite file or a SQL script.");
        body = { file: { name: file.name, content_base64: await readBase64(file), dialect }, options: { ...opts, name } };
      } else {
        if (!cid) throw new Error("Add a connection first (Admin).");
        const sel = picked.length ? { tables: picked } : schema ? { schemas: [`${catalog}.${schema}`] } : null;
        if (!sel) throw new Error("Pick a schema or some tables.");
        body = { connection_id: cid, ...sel, options: { ...opts, name } };
      }
      const r = await post<{ job_id: number }>("/api/scans", body);
      const done = await waitForJob(r.job_id, setJob);
      if (done.status === "succeeded") {
        setWarnings(done.result.warnings || []);
        onDraft(name || done.result.onto.ontology.name || "model", done.result.onto);
      } else {
        setErr(done.error || `The scan ${done.status}.`);
      }
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      busy.current = false;
    }
  };

  const running = job && (job.status === "queued" || job.status === "running");
  return (
    <section>
      <h2>New model</h2>
      <div className="tabs">
        {(["connection", "file", "ossie"] as Source[]).map((s) => (
          <button key={s} className={source === s ? "on" : ""} onClick={() => setSource(s)}>
            {{ connection: "Unity Catalog", file: "SQLite file or SQL script", ossie: "Ossie file" }[s]}
          </button>
        ))}
      </div>
      <div className="card">
        {source === "connection" && (
          <div className="grid2">
            <label>Connection
              <select value={cid ?? ""} onChange={(e) => setCid(Number(e.target.value))}>
                {conns.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.scan_auth.mode === "user" ? "runs as you" : "service identity"})</option>)}
              </select>
            </label>
            <label>Catalog
              <div className="row">
                <select value={catalog} onChange={(e) => { setCatalog(e.target.value); setSchemas([]); setSchema(""); setTables([]); setPicked([]); }}>
                  <option value="" />
                  {catalogs.map((c) => <option key={c}>{c}</option>)}
                </select>
                <button onClick={() => cid && browse(`/api/connections/${cid}/catalogs`, setCatalogs)}>List</button>
              </div>
            </label>
            <label>Schema
              <div className="row">
                <select value={schema} onChange={(e) => { setSchema(e.target.value); setTables([]); setPicked([]); }}>
                  <option value="" />
                  {schemas.map((c) => <option key={c}>{c}</option>)}
                </select>
                <button disabled={!catalog} onClick={() => browse(`/api/connections/${cid}/catalogs/${enc(catalog)}/schemas`, setSchemas)}>List</button>
              </div>
            </label>
            <label>Tables (none ticked means the whole schema)
              <button disabled={!schema} onClick={() => browse(`/api/connections/${cid}/catalogs/${enc(catalog)}/schemas/${enc(schema)}/tables`, setTables)}>List tables</button>
            </label>
            {tables.length > 0 && (
              <div className="checks span2">
                {tables.map((t) => (
                  <label key={t.full_name}>
                    <input type="checkbox" checked={picked.includes(t.full_name)}
                           onChange={(e) => setPicked(e.target.checked ? [...picked, t.full_name] : picked.filter((x) => x !== t.full_name))} />
                    {t.name} <span className="muted">{t.type.toLowerCase()}</span>
                  </label>
                ))}
              </div>
            )}
          </div>
        )}
        {source !== "connection" && (
          <div className="grid2">
            <label>File<input type="file" accept={source === "ossie" ? ".yaml,.yml,.json" : ".db,.sqlite,.sqlite3,.sql"}
                              onChange={(e) => setFile(e.target.files?.[0] || null)} /></label>
            {source === "file" && (
              <label>SQL dialect
                <select value={dialect} onChange={(e) => setDialect(e.target.value)}>
                  {["auto", "mysql", "postgres", "tsql", "oracle", "snowflake", "databricks", "bigquery", "redshift", "duckdb", "teradata"].map((d) => <option key={d}>{d}</option>)}
                </select>
              </label>
            )}
          </div>
        )}
        <div className="grid2">
          <label>Model name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Sales" /></label>
          {source !== "ossie" && (
            <div className="checks">
              {(["profile", "verify_joins", "lineage", "query_history"] as const).map((k) => (
                <label key={k}><input type="checkbox" checked={opts[k]} onChange={(e) => setOpts({ ...opts, [k]: e.target.checked })} />
                  {{ profile: "Profile data", verify_joins: "Verify joins by value overlap", lineage: "Read lineage", query_history: "Mine joins from query history" }[k]}
                </label>
              ))}
              <label>Auto-accept joins at confidence ≥ {opts.threshold.toFixed(2)}
                <input type="range" min={0.5} max={0.99} step={0.01} value={opts.threshold}
                       onChange={(e) => setOpts({ ...opts, threshold: Number(e.target.value) })} />
              </label>
            </div>
          )}
        </div>
        <div className="row">
          <button className="primary" disabled={!!running} onClick={start}>{source === "ossie" ? "Open" : "Analyze and build"}</button>
          {running && <button onClick={() => post(`/api/jobs/${job!.id}/cancel`)}>Cancel</button>}
        </div>
        {job && running && (
          <div className="progress"><div style={{ width: `${Math.round(job.progress * 100)}%` }} /><span>{job.message}</span></div>
        )}
        {err && <p className="bad">{err}</p>}
        {warnings.length > 0 && <ul className="muted">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>}
      </div>
    </section>
  );
}
