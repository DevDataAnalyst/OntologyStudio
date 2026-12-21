"""Settings, read from environment variables (see .env.example). No secret values live here."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    database_url: str = "sqlite:///./data/ontostudio.db"
    store: str = "git:./data/models"
    # sign-in
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_client_id: str = ""
    oidc_scopes: str = "openid profile email"
    oidc_roles_claim: str = "roles"
    oidc_role_map: dict = field(default_factory=dict)   # IdP group or role -> studio role
    local_admin: bool = True                            # first-setup account; turn off once OIDC works
    local_admin_token_ref: str = "env:ONTOSTUDIO_LOCAL_ADMIN_TOKEN"
    # behaviour
    four_eyes: bool = False                             # the author of a plan can't approve it
    inprocess_worker: bool = True                       # run jobs inside the api (laptop); compose adds a worker
    max_tables: int = 100
    web_dist: str = ""
    cors_origins: list = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        try:
            role_map = json.loads(e("ONTOSTUDIO_OIDC_ROLE_MAP", "") or "{}")
        except ValueError:
            role_map = {}
        return cls(
            database_url=e("ONTOSTUDIO_DATABASE_URL", cls.database_url),
            store=e("ONTOSTUDIO_STORE", cls.store),
            oidc_issuer=e("ONTOSTUDIO_OIDC_ISSUER", "").rstrip("/"),
            oidc_audience=e("ONTOSTUDIO_OIDC_AUDIENCE", ""),
            oidc_client_id=e("ONTOSTUDIO_OIDC_CLIENT_ID", ""),
            oidc_scopes=e("ONTOSTUDIO_OIDC_SCOPES", cls.oidc_scopes),
            oidc_roles_claim=e("ONTOSTUDIO_OIDC_ROLES_CLAIM", cls.oidc_roles_claim),
            oidc_role_map=role_map,
            local_admin=_bool("ONTOSTUDIO_LOCAL_ADMIN", True),
            local_admin_token_ref=e("ONTOSTUDIO_LOCAL_ADMIN_TOKEN_REF", cls.local_admin_token_ref),
            four_eyes=_bool("ONTOSTUDIO_FOUR_EYES", False),
            inprocess_worker=_bool("ONTOSTUDIO_INPROCESS_WORKER", True),
            max_tables=int(e("ONTOSTUDIO_MAX_TABLES", "100")),
            web_dist=e("ONTOSTUDIO_WEB_DIST", ""),
            cors_origins=[o for o in e("ONTOSTUDIO_CORS_ORIGINS", "").split(",") if o],
        )
