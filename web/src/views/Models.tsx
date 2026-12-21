import { useEffect, useState } from "react";
import { api, enc } from "../api";
import type { Me, Onto, Report, Version } from "../types";
import type { OpenModel } from "./Editor";

interface Row { name: string; latest: Version | null }

export async function loadModel(name: string, version?: string, branch?: string): Promise<OpenModel> {
  const q = new URLSearchParams();
  if (version) q.set("version", version);
  if (branch) q.set("branch", branch);
  const m = await api<{ model: string; version: string; branch: string; onto: Onto; report: Report }>(
    `/api/models/${enc(name)}?${q}`);
  return { name: m.model, version: m.version, branch: m.branch, onto: m.onto, report: m.report, dirty: false };
}

export default function Models({ me, onOpen }: { me: Me; onOpen: (m: OpenModel) => void }) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    api<Row[]>("/api/models").then(setRows).catch((e) => setErr(e.message));
  }, []);
  return (
    <section>
      <h2>Models</h2>
      {err && <p className="bad">{err}</p>}
      {rows && rows.length === 0 && <p className="muted">No models yet.{me.can.edit && " Start one under New model."}</p>}
      {rows && rows.length > 0 && (
        <table>
          <thead><tr><th>Model</th><th>Last change</th><th>By</th><th>When</th><th /></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name}>
                <td>{r.name}</td>
                <td>{r.latest?.message.split("\n")[0]}</td>
                <td>{r.latest?.author}</td>
                <td>{r.latest?.at.replace("T", " ").slice(0, 16)}</td>
                <td><button onClick={() => loadModel(r.name).then(onOpen).catch((e) => setErr(e.message))}>Open</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
