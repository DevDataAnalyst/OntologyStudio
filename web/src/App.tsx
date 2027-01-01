import { useEffect, useState } from "react";
import { api } from "./api";
import { finishOidc, session, type AuthConfig } from "./auth";
import type { Me, Onto } from "./types";
import Admin from "./views/Admin";
import Editor, { type OpenModel } from "./views/Editor";
import Models from "./views/Models";
import Plans from "./views/Plans";
import Scan from "./views/Scan";
import SignIn from "./views/SignIn";

type View = "models" | "scan" | "editor" | "plans" | "admin";

export default function App() {
  const [cfg, setCfg] = useState<AuthConfig | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState<View>("models");
  const [open, setOpen] = useState<OpenModel | null>(null);
  const [dbx, setDbx] = useState(session.databricks() || "");

  useEffect(() => {
    (async () => {
      try {
        const c = await api<AuthConfig>("/api/auth/config");
        setCfg(c);
        await finishOidc(c);
        if (session.token()) setMe(await api<Me>("/api/me"));
      } catch (e) {
        session.signOut();
        setError(String((e as Error).message));
      }
    })();
  }, []);

  if (!cfg) return <div className="center">{error || "Loading…"}</div>;
  if (!me) return <SignIn cfg={cfg} error={error} onSignedIn={setMe} />;

  const openModel = (m: OpenModel) => {
    setOpen(m);
    setView("editor");
  };
  const openDraft = (name: string, onto: Onto) =>
    openModel({ name, version: "", branch: "main", onto, dirty: true, draft: true });

  return (
    <div className="app">
      <header>
        <strong>Ontology Studio</strong>
        <nav>
          <button className={view === "models" ? "on" : ""} onClick={() => setView("models")}>Models</button>
          {me.can.edit && <button className={view === "scan" ? "on" : ""} onClick={() => setView("scan")}>New model</button>}
          {open && <button className={view === "editor" ? "on" : ""} onClick={() => setView("editor")}>Editor: {open.name}</button>}
          <button className={view === "plans" ? "on" : ""} onClick={() => setView("plans")}>Deployments</button>
          {me.can.admin && <button className={view === "admin" ? "on" : ""} onClick={() => setView("admin")}>Admin</button>}
        </nav>
        <span className="grow" />
        <label className="dbx" title="Only for connections that run SQL as you. Kept in this browser tab, never saved.">
          Databricks token
          <input type="password" value={dbx} placeholder="for run-as-you connections"
                 onChange={(e) => { setDbx(e.target.value); session.setDatabricks(e.target.value); }} />
        </label>
        <span className="who">{me.email || me.name || me.subject} · {me.roles.join(", ")}</span>
        <button onClick={() => { session.signOut(); setMe(null); }}>Sign out</button>
      </header>
      <main>
        {view === "models" && <Models me={me} onOpen={openModel} />}
        {view === "scan" && <Scan onDraft={openDraft} />}
        {view === "editor" && open && <Editor me={me} model={open} onChange={setOpen} />}
        {view === "plans" && <Plans me={me} />}
        {view === "admin" && <Admin />}
      </main>
    </div>
  );
}
