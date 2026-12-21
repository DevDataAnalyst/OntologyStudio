"""
Sign-in and roles (FR-26).

  OIDC     Bearer access or ID tokens from the client's identity provider (Entra ID, Okta, Google),
           checked against the issuer's published keys, audience and expiry. Roles come from a
           claim (ONTOSTUDIO_OIDC_ROLES_CLAIM, mapped through ONTOSTUDIO_OIDC_ROLE_MAP) plus grants
           an admin adds in the studio (role_grants table).
  local    one admin token for first setup, read from a secret reference. Turn it off with
           ONTOSTUDIO_LOCAL_ADMIN=false once OIDC works.

Roles: viewer < modeller < steward; deployer approves and applies plans; admin can do everything.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass, field

from sqlalchemy import select

from ontostudio.connectors.databricks_sql import resolve_secret

from .config import Settings
from .db import role_grants

ROLES = ("viewer", "modeller", "steward", "deployer", "admin")
# what each action needs (admin always passes)
NEEDS = {
    "view": {"viewer", "modeller", "steward", "deployer"},
    "edit": {"modeller", "steward"},              # scan, save, edit
    "plan": {"modeller", "steward", "deployer"},  # dry runs are read-only
    "deploy": {"deployer"},                       # approve, reject, apply
    "admin": set(),
}


class AuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Principal:
    subject: str
    email: str = ""
    name: str = ""
    roles: set = field(default_factory=set)
    method: str = "oidc"

    @property
    def label(self) -> str:
        return self.email or self.name or self.subject

    def can(self, action: str) -> bool:
        return "admin" in self.roles or bool(self.roles & NEEDS[action])

    def to_dict(self) -> dict:
        return {"subject": self.subject, "email": self.email, "name": self.name, "roles": sorted(self.roles),
                "method": self.method, "can": {a: self.can(a) for a in NEEDS}}


class Authenticator:
    def __init__(self, settings: Settings, engine, jwks_client=None):
        self.s, self.engine = settings, engine
        self._jwks = jwks_client
        self._discovery: dict | None = None

    # ------------------------------------------------------------------------------------------ #
    def config(self) -> dict:
        return {"oidc": ({"issuer": self.s.oidc_issuer, "client_id": self.s.oidc_client_id,
                          "scopes": self.s.oidc_scopes} if self.s.oidc_issuer else None),
                "local_admin": self.s.local_admin and bool(resolve_secret(self.s.local_admin_token_ref))}

    def _jwks_client(self):
        if self._jwks is None:
            import httpx  # noqa: PLC0415
            import jwt  # noqa: PLC0415
            if self._discovery is None:
                self._discovery = httpx.get(f"{self.s.oidc_issuer}/.well-known/openid-configuration",
                                            timeout=10).json()
            self._jwks = jwt.PyJWKClient(self._discovery["jwks_uri"], cache_keys=True)
        return self._jwks

    def _grants(self, *subjects: str) -> set:
        subs = [s.lower() for s in subjects if s]
        if not subs:
            return set()
        with self.engine.connect() as c:
            rows = c.execute(select(role_grants.c.role).where(role_grants.c.subject.in_(subs))).all()
        return {r.role for r in rows}

    def authenticate(self, authorization: str | None) -> Principal:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise AuthError(401, "Sign in first.")
        token = authorization.split(" ", 1)[1].strip()
        if self.s.local_admin:
            admin = resolve_secret(self.s.local_admin_token_ref)
            if admin and hmac.compare_digest(token.encode(), admin.encode()):
                return Principal(subject="local-admin", name="Local admin", roles={"admin"}, method="local")
        if not self.s.oidc_issuer:
            raise AuthError(401, "That token isn't valid here.")
        import jwt  # noqa: PLC0415
        try:
            key = self._jwks_client().get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256", "RS384", "RS512", "ES256", "ES384"],
                                audience=self.s.oidc_audience or self.s.oidc_client_id or None,
                                issuer=self.s.oidc_issuer,
                                options={"require": ["exp", "iss", "sub"],
                                         "verify_aud": bool(self.s.oidc_audience or self.s.oidc_client_id)})
        except jwt.PyJWTError as e:
            raise AuthError(401, f"Sign-in token rejected: {e}") from e
        email = str(claims.get("email") or claims.get("preferred_username") or claims.get("upn") or "")
        raw = claims.get(self.s.oidc_roles_claim) or []
        raw = raw if isinstance(raw, list) else [raw]
        roles = {self.s.oidc_role_map.get(str(r), str(r)) for r in raw}
        roles = {r for r in roles if r in ROLES} | self._grants(email, str(claims["sub"]))
        if not roles:
            roles = {"viewer"}
        return Principal(subject=str(claims["sub"]), email=email, name=str(claims.get("name") or ""), roles=roles)
