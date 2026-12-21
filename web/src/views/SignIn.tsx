import { useState } from "react";
import { api } from "../api";
import { session, startOidc, type AuthConfig } from "../auth";
import type { Me } from "../types";

export default function SignIn({ cfg, error, onSignedIn }: { cfg: AuthConfig; error: string; onSignedIn: (m: Me) => void }) {
  const [token, setToken] = useState("");
  const [msg, setMsg] = useState(error);
  return (
    <div className="center card narrow">
      <h1>Ontology Studio</h1>
      {msg && <p className="bad">{msg}</p>}
      {cfg.oidc && <button className="primary" onClick={() => startOidc(cfg.oidc!).catch((e) => setMsg(e.message))}>Sign in</button>}
      {cfg.local_admin && (
        <form onSubmit={async (e) => {
          e.preventDefault();
          session.setToken(token);
          try {
            onSignedIn(await api<Me>("/api/me"));
          } catch (err) {
            session.signOut();
            setMsg((err as Error).message);
          }
        }}>
          <p className="muted">First setup: sign in with the local admin token. Turn it off once sign-in through your identity provider works.</p>
          <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Local admin token" />
          <button type="submit">Use admin token</button>
        </form>
      )}
      {!cfg.oidc && !cfg.local_admin && <p>No sign-in method is set up. See the setup guide.</p>}
    </div>
  );
}
