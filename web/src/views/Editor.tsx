import { useState } from "react";
import { ApiError, post } from "../api";
import type { Me, Onto, Report } from "../types";
import Deploy from "./Deploy";
import Forms from "./Forms";
import Graph from "./Graph";
import History from "./History";
import Lineage from "./Lineage";
import Yaml from "./Yaml";

export interface OpenModel {
  name: string;
  version: string;          // the version this editor opened ("" for a new model)
  branch: string;
  onto: Onto;
  report?: Report;
  dirty: boolean;
  draft?: boolean;          // never saved yet
}

type Tab = "graph" | "forms" | "yaml" | "history" | "lineage" | "deploy";

export default function Editor({ me, model, onChange }: { me: Me; model: OpenModel; onChange: (m: OpenModel) => void }) {
  const [tab, setTab] = useState<Tab>("graph");
  const [message, setMessage] = useState("");
  const [branch, setBranch] = useState(model.branch);
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [report, setReport] = useState<Report | undefined>(model.report);

  /** Run a server-side edit (it keeps relationship pairs and indexes consistent) and take the result. */
  const edit = async (op: string, args: Record<string, unknown>) => {
    try {
      const r = await post<{ onto: Onto }>("/api/edit", { onto: model.onto, op, args });
      onChange({ ...model, onto: r.onto, dirty: true });
    } catch (e) {
      setStatus({ ok: false, text: (e as Error).message });
    }
  };
  const setLocal = (onto: Onto) => onChange({ ...model, onto, dirty: true });

  const save = async () => {
    setStatus(null);
    try {
      const r = await post<{ version: { id: string; branch: string }; report: Report }>(
        `/api/models/${encodeURIComponent(model.name)}`,
        { onto: model.onto, message: message || "Edit in the studio", branch, parent: model.draft ? null : model.version || null });
      setReport(r.report);
      onChange({ ...model, version: r.version.id, branch: r.version.branch, dirty: false, draft: false });
      setMessage("");
      setStatus({ ok: true, text: `Saved ${r.version.id.slice(0, 12)} on ${r.version.branch}.` });
    } catch (e) {
      const err = e as ApiError;
      if (err.detail && typeof err.detail === "object" && "report" in (err.detail as any)) setReport((err.detail as any).report);
      setStatus({ ok: false, text: err.message });
    }
  };

  const readOnly = !me.can.edit;
  return (
    <section className="editor">
      <div className="editor-head">
        <h2>{model.name} <span className="muted">{model.draft ? "new, not saved" : `${model.branch} · ${model.version.slice(0, 12)}`}{model.dirty && " · unsaved edits"}</span></h2>
        {!readOnly && (
          <div className="row savebar">
            <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="What changed (commit message)" />
            <input className="short" value={branch} onChange={(e) => setBranch(e.target.value)} title="main, or a draft branch such as drafts/you/model" />
            <button className="primary" disabled={!model.dirty && !model.draft} onClick={save}>Save version</button>
          </div>
        )}
        {status && <p className={status.ok ? "good" : "bad"}>{status.text}</p>}
        {report && !report.ok && <p className="bad">{report.headline}</p>}
      </div>
      <div className="tabs">
        {(["graph", "forms", "yaml", "history", "lineage", "deploy"] as Tab[]).map((t) => (
          <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>
            {{ graph: "Graph", forms: "Classes and metrics", yaml: "Ossie YAML", history: "History", lineage: "Lineage", deploy: "Deploy" }[t]}
          </button>
        ))}
      </div>
      {tab === "graph" && <Graph onto={model.onto} readOnly={readOnly} edit={edit} setLocal={setLocal} />}
      {tab === "forms" && <Forms onto={model.onto} readOnly={readOnly} edit={edit} />}
      {tab === "yaml" && <Yaml onto={model.onto} />}
      {tab === "history" && !model.draft && <History model={model} onOpen={onChange} />}
      {tab === "lineage" && !model.draft && <Lineage model={model} />}
      {tab === "deploy" && !model.draft && <Deploy me={me} model={model} />}
      {model.draft && ["history", "lineage", "deploy"].includes(tab) && <p className="muted">Save the model first.</p>}
    </section>
  );
}
