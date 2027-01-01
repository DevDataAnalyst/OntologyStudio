import { useEffect, useState } from "react";
import { api, enc } from "../api";
import type { Version } from "../types";
import type { OpenModel } from "./Editor";
import { loadModel } from "./Models";

export default function History({ model, onOpen }: { model: OpenModel; onOpen: (m: OpenModel) => void }) {
  const [rows, setRows] = useState<Version[]>([]);
  const [pick, setPick] = useState<string[]>([]);
  const [diff, setDiff] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    api<Version[]>(`/api/models/${enc(model.name)}/history?branch=${enc(model.branch)}`).then(setRows).catch((e) => setErr(e.message));
  }, [model.name, model.branch, model.version]);

  const compare = async () => {
    const [a, b] = [...pick].sort((x, y) => rows.findIndex((r) => r.id === y) - rows.findIndex((r) => r.id === x));
    setDiff(await api<string>(`/api/models/${enc(model.name)}/diff?old=${a}&new=${b}`));
  };
  return (
    <div className="card">
      {err && <p className="bad">{err}</p>}
      <table>
        <thead><tr><th /><th>Version</th><th>Message</th><th>By</th><th>When</th><th /></tr></thead>
        <tbody>
          {rows.map((v) => (
            <tr key={v.id} className={v.id === model.version ? "current" : ""}>
              <td><input type="checkbox" checked={pick.includes(v.id)}
                         onChange={(e) => setPick(e.target.checked ? [...pick, v.id].slice(-2) : pick.filter((x) => x !== v.id))} /></td>
              <td><code>{v.id.slice(0, 12)}</code></td>
              <td>{v.message.split("\n")[0]}</td>
              <td>{v.author}</td>
              <td>{v.at.replace("T", " ").slice(0, 16)}</td>
              <td><button disabled={model.dirty} title={model.dirty ? "Save or drop your edits first" : ""}
                          onClick={() => loadModel(model.name, v.id, model.branch).then(onOpen)}>Open</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button disabled={pick.length !== 2} onClick={compare}>Compare the two ticked versions</button>
      {diff !== "" && <pre className="diff">{diff || "No differences."}</pre>}
    </div>
  );
}
