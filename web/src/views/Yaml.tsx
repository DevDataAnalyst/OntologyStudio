import { useEffect, useState } from "react";
import { post } from "../api";
import type { Onto, Report } from "../types";

export default function Yaml({ onto }: { onto: Onto }) {
  const [r, setR] = useState<{ text: string; report: Report } | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    post<{ text: string; report: Report }>("/api/preview", { onto }).then(setR).catch((e) => setErr(e.message));
  }, [onto]);
  if (err) return <p className="bad">{err}</p>;
  if (!r) return <p className="muted">Building the YAML…</p>;
  return (
    <div className="card">
      <p className={r.report.ok ? "good" : "bad"}>{r.report.headline}</p>
      {r.report.findings.filter((f) => f.severity !== "info").map((f, i) => (
        <p key={i} className={f.severity === "error" ? "bad" : "warn"}>[{f.check}] {f.path || "(root)"}: {f.message}{f.hint ? ` Fix: ${f.hint}` : ""}</p>
      ))}
      <div className="row">
        <button onClick={() => {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([r.text], { type: "text/yaml" }));
          a.download = `${onto.ontology?.name || "model"}.ossie.yaml`;
          a.click();
        }}>Download</button>
      </div>
      <pre className="yaml">{r.text}</pre>
    </div>
  );
}
