import { useEffect, useState } from "react";
import { api, post, waitForJob } from "../api";
import type { Me, PlanDoc } from "../types";
import { PlanView } from "./Deploy";

interface PlanRow { id: number; model: string; version: string; status: string; created_by: string; created_at: string; decided_by?: string; target: any }
interface Dep { id: number; model: string; version: string; target_key: string; deployed_by: string; identity: string; finished_at: string; ok: boolean; steps: any[] }

export default function Plans({ me }: { me: Me }) {
  const [plans, setPlans] = useState<PlanRow[]>([]);
  const [deps, setDeps] = useState<Dep[]>([]);
  const [open, setOpen] = useState<{ row: PlanRow; doc: PlanDoc } | null>(null);
  const [err, setErr] = useState("");
  const load = () => {
    api<PlanRow[]>("/api/plans").then(setPlans).catch((e) => setErr(e.message));
    api<Dep[]>("/api/deployments").then(setDeps).catch((e) => setErr(e.message));
  };
  useEffect(load, []);
  const act = async (id: number, what: "approve" | "reject" | "apply") => {
    setErr("");
    try {
      const r = await post<any>(`/api/plans/${id}/${what}`);
      if (what === "apply") {
        const j = await waitForJob(r.job_id, () => undefined);
        if (j.status !== "succeeded") setErr(j.error || `The apply ${j.status}.`);
      }
      load();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <section>
      <h2>Plans</h2>
      {err && <p className="bad">{err}</p>}
      <table>
        <thead><tr><th>#</th><th>Model</th><th>Version</th><th>Target</th><th>Status</th><th>Planned by</th><th>Decided by</th><th /></tr></thead>
        <tbody>
          {plans.map((p) => (
            <tr key={p.id}>
              <td>{p.id}</td><td>{p.model}</td><td><code>{p.version.slice(0, 12)}</code></td>
              <td>{p.target?.catalog}.{p.target?.schema}</td><td>{p.status}</td><td>{p.created_by}</td><td>{p.decided_by}</td>
              <td className="row">
                <button onClick={async () => { const d = await api<any>(`/api/plans/${p.id}`); setOpen({ row: p, doc: d.plan }); }}>View</button>
                {me.can.deploy && p.status === "planned" && <><button onClick={() => act(p.id, "approve")}>Approve</button><button onClick={() => act(p.id, "reject")}>Reject</button></>}
                {me.can.deploy && p.status === "approved" && <button className="primary" onClick={() => act(p.id, "apply")}>Apply</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {open && <div className="card"><h3>Plan {open.row.id}</h3><PlanView plan={open.doc} /></div>}
      <h2>Deployment log</h2>
      <table>
        <thead><tr><th>When</th><th>Model</th><th>Version</th><th>Target</th><th>By</th><th>As</th><th>Result</th></tr></thead>
        <tbody>
          {deps.map((d) => (
            <tr key={d.id}>
              <td>{String(d.finished_at).slice(0, 16)}</td><td>{d.model}</td><td><code>{d.version.slice(0, 12)}</code></td>
              <td>{d.target_key.split(":")[1]}</td><td>{d.deployed_by}</td><td>{d.identity}</td>
              <td className={d.ok ? "good" : "bad"}>{d.ok ? "ok" : `${d.steps.filter((s) => s.status !== "ok").length} failed`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
