import { useEffect, useState } from "react";
import { api, post } from "../api";
import type { Connection } from "../types";

const ROLES = ["viewer", "modeller", "steward", "deployer", "admin"];

export default function Admin() {
  const [conns, setConns] = useState<Connection[]>([]);
  const [grants, setGrants] = useState<{ subject: string; role: string; granted_by: string }[]>([]);
  const [audit, setAudit] = useState<any[]>([]);
  const [err, setErr] = useState("");
  const [c, setC] = useState({ name: "", host: "", warehouse_id: "", scan_mode: "user", scan_ref: "", deploy_mode: "user", deploy_ref: "" });
  const [g, setG] = useState({ subject: "", role: "modeller" });
  const load = () => {
    api<Connection[]>("/api/connections").then(setConns).catch((e) => setErr(e.message));
    api<any[]>("/api/roles").then(setGrants).catch((e) => setErr(e.message));
    api<any[]>("/api/audit?limit=100").then(setAudit).catch((e) => setErr(e.message));
  };
  useEffect(load, []);
  const addConn = async () => {
    setErr("");
    try {
      await post("/api/connections", {
        name: c.name, host: c.host, warehouse_id: c.warehouse_id,
        scan_auth: { mode: c.scan_mode, secret_ref: c.scan_mode === "service" && c.scan_ref ? c.scan_ref : null },
        deploy_auth: { mode: c.deploy_mode, secret_ref: c.deploy_mode === "service" && c.deploy_ref ? c.deploy_ref : null },
      });
      load();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <section className="forms">
      {err && <p className="bad">{err}</p>}
      <div className="card">
        <h3>Connections</h3>
        <p className="muted">The studio stores where to find a secret (env:NAME or file:/run/secrets/name), never the secret itself.
          "As the user" runs SQL with each person's own Databricks token, so their grants apply.</p>
        <table className="small">
          <thead><tr><th>Name</th><th>Host</th><th>Scan runs as</th><th>Deploy runs as</th></tr></thead>
          <tbody>{conns.map((x) => (
            <tr key={x.id}><td>{x.name}</td><td>{x.config.host}</td>
              <td>{x.scan_auth.mode === "user" ? "the user" : `service ${x.scan_auth.secret_ref || "(SDK default)"}`}</td>
              <td>{x.deploy_auth.mode === "user" ? "the user" : `service ${x.deploy_auth.secret_ref || "(SDK default)"}`}</td></tr>
          ))}</tbody>
        </table>
        <div className="grid2">
          <label>Name<input value={c.name} onChange={(e) => setC({ ...c, name: e.target.value })} /></label>
          <label>Workspace host<input value={c.host} onChange={(e) => setC({ ...c, host: e.target.value })} placeholder="adb-123.azuredatabricks.net" /></label>
          <label>SQL warehouse ID<input value={c.warehouse_id} onChange={(e) => setC({ ...c, warehouse_id: e.target.value })} /></label>
          <span />
          {(["scan", "deploy"] as const).map((k) => (
            <label key={k}>{k === "scan" ? "Scan (read-only)" : "Deploy"} runs as
              <div className="row">
                <select value={(c as any)[`${k}_mode`]} onChange={(e) => setC({ ...c, [`${k}_mode`]: e.target.value })}>
                  <option value="user">the signed-in user</option>
                  <option value="service">a service identity</option>
                </select>
                {(c as any)[`${k}_mode`] === "service" &&
                  <input value={(c as any)[`${k}_ref`]} onChange={(e) => setC({ ...c, [`${k}_ref`]: e.target.value })} placeholder="env:NAME (blank: SDK default)" />}
              </div>
            </label>
          ))}
          <button className="primary" disabled={!c.name || !c.host || !c.warehouse_id} onClick={addConn}>Add connection</button>
        </div>
      </div>
      <div className="card">
        <h3>Roles</h3>
        <p className="muted">Roles also come from your identity provider's roles claim. Grants here add to them.</p>
        <table className="small"><tbody>{grants.map((x, i) => <tr key={i}><td>{x.subject}</td><td>{x.role}</td><td className="muted">by {x.granted_by}</td></tr>)}</tbody></table>
        <div className="row">
          <input value={g.subject} onChange={(e) => setG({ ...g, subject: e.target.value })} placeholder="e-mail" />
          <select value={g.role} onChange={(e) => setG({ ...g, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select>
          <button disabled={!g.subject} onClick={() => post("/api/roles", g).then(load).catch((e) => setErr(e.message))}>Grant</button>
        </div>
      </div>
      <div className="card">
        <h3>Audit</h3>
        <table className="small">
          <thead><tr><th>When</th><th>Who</th><th>What</th><th>Object</th><th>As</th></tr></thead>
          <tbody>{audit.map((a) => <tr key={a.id}><td>{String(a.at).slice(0, 19)}</td><td>{a.actor}</td><td>{a.action}</td><td>{a.object}</td><td>{a.identity}</td></tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}
