// Sign-in. OIDC authorization code with PKCE against the client's identity provider, or the local
// admin token for first setup. Tokens live in sessionStorage only: closing the tab signs you out.

const TOKEN = "ontostudio.token";
const DBX = "ontostudio.databricks";
const PKCE = "ontostudio.pkce";

export interface AuthConfig {
  oidc: { issuer: string; client_id: string; scopes: string } | null;
  local_admin: boolean;
}

export const session = {
  token: () => sessionStorage.getItem(TOKEN),
  setToken: (t: string) => sessionStorage.setItem(TOKEN, t),
  // A Databricks token for connections that run SQL as you. Never sent anywhere but this studio's API.
  databricks: () => sessionStorage.getItem(DBX),
  setDatabricks: (t: string) => (t ? sessionStorage.setItem(DBX, t) : sessionStorage.removeItem(DBX)),
  signOut: () => {
    sessionStorage.removeItem(TOKEN);
    sessionStorage.removeItem(DBX);
  },
};

function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const a = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  a.forEach((b) => (s += String.fromCharCode(b)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function discovery(issuer: string) {
  const r = await fetch(`${issuer}/.well-known/openid-configuration`);
  if (!r.ok) throw new Error("Could not reach the identity provider.");
  return r.json();
}

export async function startOidc(cfg: NonNullable<AuthConfig["oidc"]>) {
  const d = await discovery(cfg.issuer);
  const verifier = b64url(crypto.getRandomValues(new Uint8Array(32)));
  const state = b64url(crypto.getRandomValues(new Uint8Array(16)));
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  sessionStorage.setItem(PKCE, JSON.stringify({ verifier, state }));
  const u = new URL(d.authorization_endpoint);
  u.search = new URLSearchParams({
    response_type: "code",
    client_id: cfg.client_id,
    redirect_uri: window.location.origin + "/",
    scope: cfg.scopes,
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  }).toString();
  window.location.assign(u.toString());
}

/** Finish the redirect: swap the code for tokens. Returns true when a sign-in just completed. */
export async function finishOidc(cfg: AuthConfig): Promise<boolean> {
  const p = new URLSearchParams(window.location.search);
  const code = p.get("code");
  if (!code || !cfg.oidc) return false;
  const saved = JSON.parse(sessionStorage.getItem(PKCE) || "{}");
  sessionStorage.removeItem(PKCE);
  window.history.replaceState({}, "", "/");
  if (!saved.state || saved.state !== p.get("state")) throw new Error("Sign-in state did not match; try again.");
  const d = await discovery(cfg.oidc.issuer);
  const r = await fetch(d.token_endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      code,
      redirect_uri: window.location.origin + "/",
      client_id: cfg.oidc.client_id,
      code_verifier: saved.verifier,
    }),
  });
  if (!r.ok) throw new Error("The identity provider refused the sign-in.");
  const t = await r.json();
  // the API checks the ID token's signature, issuer, audience (the client id) and expiry
  session.setToken(t.id_token || t.access_token);
  return true;
}
