import { useEffect, useState } from "react";
import { api, enc, post, waitForJob } from "../api";
import type { Connection, Job, Me, PlanDoc } from "../types";
import type { OpenModel } from "./Editor";

interface Compiled {
  deployable: boolean;
  preflight: string[];
  notes: string[];
  artifacts: { kind: string; target: string; sql?: string }[];
  loss: any;
}

export function LossTable({ loss }: { loss: any }) {
  if (!loss?.facets) return null;
  return (
    <table className="small">
      <thead><tr><th>What</th><th>In the model</th>{loss.targets.map((t: any) => <th key={t.key}>{t.label}</th>)}</tr></thead>
      <tbody>
        {loss.facets.map(([k, label]: [string, string]) => (
          <tr key={k}>
            <td>{label}</td><td>{loss.source[k]}</td>
            {loss.targets.map((t: any) => {
              const total = loss.source[k];
              const kept = t.kept?.[k];
              const cls = !total ? "" : kept === total ? "good" : "warn";
              return <td key={t.key} className={cls}>{t.kept == null ? "error" : !total ? "—" : kept === total ? "all" : `${kept} of ${total}`}</td>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function PlanView({ plan }: { plan: PlanDoc }) {
  const [show, setShow] = useState<number | null>(null);
  const changing = plan.actions.filter((a) => a.op !== "unchanged");
  return (
    <div>
      <p><strong>{changing.length === 0 ? "Nothing to change." : `${changing.length} change(s)`}</strong>{" "}
        <span className="muted">{Object.entries(plan.counts).map(([k, v]) => `${v} ${k}`).join(", ")} · fingerprint {plan.fingerprint.slice(0, 12)}</span></p>
      {plan.notes.map((n, i) => <p key={i} className="warn">{n}</p>)}
      <table className="small">
        <thead><tr><th>Action</th><th>Kind</th><th>Object</th><th>Why</th><th /></tr></thead>
        <tbody>
          {plan.actions.map((a, i) => (
            <tr key={i} className={`op-${a.op}`}>
              <td>{a.op}</td><td>{a.kind}</td><td>{a.target}</td><td className="muted">{a.reason}</td>
              <td>{(a.sql || a.body) && <button onClick={() => setShow(show === i ? null : i)}>{show === i ? "Hide" : "Show"}</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {show !== null && <pre className="yaml">{plan.actions[show].sql || plan.actions[show].body}</pre>}
      <h4>What the target keeps of the model</h4>
      <LossTable loss={plan.loss} />
    </div>
  );
}

export default function Deploy({ me, model }: { me: Me; model: OpenModel }) {
  const [conns, setConns] = useState<Connection[]>([]);
  const [cid, setCid] = useState<number | null>(null);
  const [target, setTarget] = useState({ catalog: "", schema: "", volume: "semantic_models" });
  const [options, setOptions] = useState({ metric_views: true, comments: true, tags: true, constraints: false, create_volume: true });
  const [compiled, setCompiled] = useState<Compiled | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [plan, setPlan] = useState<{ id: number; doc: PlanDoc; status: string } | null>(null);
  const [result, setResult] = useState<any>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api<Connection[]>("/api/connections").then((c) => { setConns(c); if (c[0]) setCid(c[0].id); }).catch((e) => setErr(e.message));
  }, []);

  const body = { version: model.version, branch: model.branch, compiler: "databricks_metric_views", target: { ...target, options } };
  const preview = async () => {
    setErr(""); setPlan(null); setResult(null);
    try { setCompiled(await post<Compiled>(`/api/models/${enc(model.name)}/compile`, body)); } catch (e) { setErr((e as Error).message); }
  };
  const makePlan = async () => {
    setErr(""); setResult(null);
    try {
      const r = await post<{ job_id: number }>("/api/plans", { ...body, model: model.name, connection_id: cid });
      const j = await waitForJob(r.job_id, setJob);
      if (j.status !== "succeeded") throw new Error(j.error || `The plan ${j.status}.`);
      if (j.result.blocked) { setCompiled(j.result.compiled); return; }
      setPlan({ id: j.result.plan_id, doc: j.result.plan, status: "planned" });
    } catch (e) { setErr((e as Error).message); }
  };
  const decide = async (what: "approve" | "reject") => {
    try { const r = await post<{ status: string }>(`/api/plans/${plan!.id}/${what}`); setPlan({ ...plan!, status: r.status }); }
    catch (e) { setErr((e as Error).message); }
  };
  const apply = async () => {
    setErr("");
    try {
      const r = await post<{ job_id: number }>(`/api/plans/${plan!.id}/apply`);
      setPlan({ ...plan!, status: "applying" });
      const j = await waitForJob(r.job_id, setJob);
      if (j.status !== "succeeded") throw new Error(j.error || `The apply ${j.status}.`);
      setResult(j.result.result);
      setPlan({ ...plan!, status: j.result.result.ok ? "applied" : "failed" });
    } catch (e) { setErr((e as Error).message); }
  };

  const running = job && (job.status === "queued" || job.status === "running");
  return (
    <div className="forms">
      <div className="card">
        <h3>Deploy version {model.version.slice(0, 12)} to Databricks</h3>
        {model.dirty && <p className="warn">You have unsaved edits; this deploys the saved version.</p>}
        <div className="grid2">
          <label>Connection
            <select value={cid ?? ""} onChange={(e) => setCid(Number(e.target.value))}>
              {conns.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.deploy_auth.mode === "user" ? "deploys as you" : "deploy identity"})</option>)}
            </select>
          </label>
          <label>Catalog<input value={target.catalog} onChange={(e) => setTarget({ ...target, catalog: e.target.value })} placeholder="where most tables live" /></label>
          <label>Schema<input value={target.schema} onChange={(e) => setTarget({ ...target, schema: e.target.value })} /></label>
          <label>Volume<input value={target.volume} onChange={(e) => setTarget({ ...target, volume: e.target.value })} /></label>
          <div className="checks span2">
            {(Object.keys(options) as (keyof typeof options)[]).map((k) => (
              <label key={k}><input type="checkbox" checked={options[k]} onChange={(e) => setOptions({ ...options, [k]: e.target.checked })} />
                {{ metric_views: "Metric views", comments: "Table and column comments", tags: "Model tags", constraints: "Informational keys", create_volume: "Create the volume if missing" }[k]}</label>
            ))}
          </div>
        </div>
        <div className="row">
          <button onClick={preview}>Preview (no connection)</button>
          {me.can.plan && <button className="primary" disabled={!cid || !!running} onClick={makePlan}>Plan against the target</button>}
        </div>
        {running && <div className="progress"><div style={{ width: `${Math.round(job!.progress * 100)}%` }} /><span>{job!.message}</span></div>}
        {err && <p className="bad">{err}</p>}
      </div>
      {compiled && !plan && (
        <div className="card">
          {compiled.preflight.length > 0
            ? <><p className="bad">These need fixing before a deploy:</p><ul>{compiled.preflight.map((p, i) => <li key={i}>{p}</li>)}</ul></>
            : <p className="good">Ready to plan: {compiled.artifacts.length} objects.</p>}
          {compiled.notes.map((n, i) => <p key={i} className="warn">{n}</p>)}
          <LossTable loss={compiled.loss} />
        </div>
      )}
      {plan && (
        <div className="card">
          <h3>Plan {plan.id} · {plan.status}</h3>
          <PlanView plan={plan.doc} />
          {me.can.deploy && plan.status === "planned" && (
            <div className="row"><button className="primary" onClick={() => decide("approve")}>Approve</button>
              <button onClick={() => decide("reject")}>Reject</button></div>
          )}
          {me.can.deploy && plan.status === "approved" && <button className="primary" onClick={apply}>Apply now</button>}
          {!me.can.deploy && plan.status === "planned" && <p className="muted">A deployer approves and applies this plan.</p>}
          {result && (
            <>
              <p className={result.ok ? "good" : "bad"}>{result.ok ? "Deployed." : "Some steps failed."}</p>
              <table className="small"><tbody>
                {result.steps.map((s: any, i: number) => <tr key={i}><td className={s.status === "ok" ? "good" : "bad"}>{s.status}</td><td>{s.op}</td><td>{s.kind}</td><td>{s.target}</td><td className="muted">{s.message}</td></tr>)}
              </tbody></table>
            </>
          )}
        </div>
      )}
    </div>
  );
}
