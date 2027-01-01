"""The REST API end to end: sign-in and roles, connections, scan job, save, plan, approve, apply."""
from __future__ import annotations

import base64
import pathlib
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fake_warehouse import FakeFiles, FakeWarehouse
from fastapi.testclient import TestClient

from ontostudio.service.api import create_app
from ontostudio.service.auth import Authenticator
from ontostudio.service.config import Settings
from ontostudio.service.db import make_engine
from ontostudio.service.handlers import Services, Worker
from ontostudio.store import GitStore

ROOT = pathlib.Path(__file__).resolve().parents[2]
ISSUER = "https://idp.example.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _Jwks:
    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": KEY.public_key()})()


def id_token(email: str, roles: list[str], sub: str | None = None, **extra) -> str:
    claims = {"iss": ISSUER, "sub": sub or email, "aud": "studio", "email": email, "roles": roles,
              "exp": int(time.time()) + 600, **extra}
    return jwt.encode(claims, KEY, algorithm="RS256")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_ADMIN_TOKEN", "admin-secret")
    s = Settings(database_url=f"sqlite:///{tmp_path}/db.sqlite", inprocess_worker=False,
                 local_admin_token_ref="env:TEST_ADMIN_TOKEN", oidc_issuer=ISSUER, oidc_audience="studio",
                 web_dist=str(tmp_path / "no-web"))
    wh, files = FakeWarehouse(), FakeFiles()
    seen = []

    def factory(conn, purpose, token):
        seen.append((purpose, token))
        wh.identity = "user" if token else "secret"
        return wh, files
    svc = Services(settings=s, engine=make_engine(s.database_url), store=GitStore(str(tmp_path / "models")),
                   factory=factory)
    app = create_app(s, svc, Authenticator(s, svc.engine, jwks_client=_Jwks()))
    client = TestClient(app)
    return {"client": client, "svc": svc, "wh": wh, "files": files, "seen": seen, "settings": s,
            "worker": Worker(svc, api_worker=True)}


def H(token, **extra):
    return {"Authorization": f"Bearer {token}", **extra}


ADMIN = H("admin-secret")


def run_jobs(env):
    while env["worker"].run_once():
        pass


def wait(env, jid, token=ADMIN):
    run_jobs(env)
    j = env["client"].get(f"/api/jobs/{jid}", headers=token).json()
    assert j["status"] == "succeeded", j
    return j["result"]


def test_health_needs_no_sign_in_and_the_rest_does(env):
    c = env["client"]
    assert c.get("/api/health").json()["status"] == "ok"
    assert c.get("/api/auth/config").json()["oidc"]["issuer"] == ISSUER
    assert c.get("/api/models").status_code == 401
    assert c.get("/api/models", headers=H("wrong")).status_code == 401
    assert c.get("/api/me", headers=ADMIN).json()["roles"] == ["admin"]
    assert "/api/plans/{pid}/approve" in c.get("/api/openapi.json").json()["paths"]


def test_oidc_roles_and_permissions(env):
    c = env["client"]
    viewer = H(id_token("v@example.com", []))
    assert c.get("/api/me", headers=viewer).json()["roles"] == ["viewer"]
    assert c.post("/api/scans", headers=viewer, json={"connection_id": 1}).status_code == 403
    expired = H(jwt.encode({"iss": ISSUER, "sub": "x", "aud": "studio", "exp": 1}, KEY, algorithm="RS256"))
    assert c.get("/api/me", headers=expired).status_code == 401
    wrong_aud = H(jwt.encode({"iss": ISSUER, "sub": "x", "aud": "other", "exp": int(time.time()) + 60}, KEY,
                             algorithm="RS256"))
    assert c.get("/api/me", headers=wrong_aud).status_code == 401
    # an admin grants a role in the studio
    assert c.post("/api/roles", headers=ADMIN, json={"subject": "v@example.com", "role": "deployer"}).status_code == 201
    assert "deployer" in c.get("/api/me", headers=viewer).json()["roles"]


def test_local_admin_can_be_switched_off(env):
    env["settings"].local_admin = False
    assert env["client"].get("/api/me", headers=ADMIN).status_code == 401


def test_file_scan_then_save_then_history(env):
    c = env["client"]
    data = base64.b64encode((ROOT / "samples" / "retail_star.db").read_bytes()).decode()
    r = c.post("/api/scans", headers=ADMIN, json={"file": {"name": "retail_star.db", "content_base64": data},
                                                   "options": {"name": "Retail"}})
    assert r.status_code == 202
    res = wait(env, r.json()["job_id"])
    assert res["report"]["ok"] and "Sale" in res["onto"]["classes"]
    saved = c.post("/api/models/retail", headers=ADMIN, json={"onto": res["onto"], "message": "First scan"})
    assert saved.status_code == 200, saved.text
    v1 = saved.json()["version"]["id"]
    got = c.get("/api/models/retail", headers=ADMIN).json()
    assert got["version"] == v1 and got["report"]["ok"]
    # an unchanged save creates no diff
    again = c.post("/api/models/retail", headers=ADMIN, json={"onto": got["onto"], "message": "no-op", "parent": v1})
    assert c.get(f"/api/models/retail/diff?old={v1}&new={again.json()['version']['id']}", headers=ADMIN).text == ""
    # an edit through the API: change a role, move a node, save, see the diff
    onto = got["onto"]
    onto = c.post("/api/edit", headers=ADMIN, json={"onto": onto, "op": "update_class",
                                                    "args": {"cid": "Region", "description": "Sales regions"}}).json()["onto"]
    onto = c.post("/api/edit", headers=ADMIN, json={"onto": onto, "op": "set_layout",
                                                    "args": {"positions": {"Sale": {"x": 10, "y": 20}}}}).json()["onto"]
    v3 = c.post("/api/models/retail", headers=ADMIN,
                json={"onto": onto, "message": "Describe regions", "parent": again.json()["version"]["id"]}).json()
    d = c.get(f"/api/models/retail/diff?old={v1}&new={v3['version']['id']}", headers=ADMIN).text
    assert "Sales regions" in d and "layout" in d
    assert c.get("/api/models/retail", headers=ADMIN).json()["onto"]["layout"]["Sale"] == {"x": 10.0, "y": 20.0}
    hist = c.get("/api/models/retail/history", headers=ADMIN).json()
    assert [h["message"] for h in hist][0] == "Describe regions"
    # a stale save is refused
    stale = c.post("/api/models/retail", headers=ADMIN, json={"onto": onto, "message": "late", "parent": v1})
    assert stale.status_code == 409


def test_invalid_model_cannot_go_to_main_but_can_go_to_a_draft(env):
    c = env["client"]
    bad = (ROOT / "samples" / "ossie" / "broken_example.ossie.yaml").read_text()
    assert c.post("/api/models/broken", headers=ADMIN, json={"text": bad, "message": "x"}).status_code == 422
    r = c.post("/api/models/broken", headers=ADMIN, json={"text": bad, "message": "wip", "branch": "drafts/admin/broken"})
    assert r.status_code == 200 and not r.json()["report"]["ok"]


def _connection(c, scan="service", deploy="service"):
    r = c.post("/api/connections", headers=ADMIN, json={
        "name": f"ws-{scan}-{deploy}", "host": "adb-1.azuredatabricks.net", "warehouse_id": "abc",
        "scan_auth": {"mode": scan, "secret_ref": "env:SCAN_TOKEN" if scan == "service" else None},
        "deploy_auth": {"mode": deploy, "secret_ref": "env:DEPLOY_TOKEN" if deploy == "service" else None}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_unity_catalog_scan_plan_approve_apply(env):
    c, wh = env["client"], env["wh"]
    cid = _connection(c)
    assert c.get(f"/api/connections/{cid}/catalogs/shop/schemas/sales/tables", headers=ADMIN).json()[0]["full_name"]
    r = c.post("/api/scans", headers=ADMIN, json={"connection_id": cid, "schemas": ["shop.sales"],
                                                   "options": {"profile": False, "name": "Sales"}})
    res = wait(env, r.json()["job_id"])
    assert res["onto"]["classes"]["Order"]["role"] == "fact"
    v = c.post("/api/models/sales", headers=ADMIN, json={"onto": res["onto"], "message": "scan"}).json()["version"]["id"]
    comp = c.post("/api/models/sales/compile", headers=ADMIN,
                  json={"version": v, "target": {"catalog": "shop", "schema": "sales"}}).json()
    assert comp["deployable"] and any(a["kind"] == "metric_view" for a in comp["artifacts"])

    modeller = H(id_token("m@example.com", ["modeller"]))
    deployer = H(id_token("d@example.com", ["deployer"]))
    pj = c.post("/api/plans", headers=modeller, json={"model": "sales", "version": v, "connection_id": cid,
                                                       "target": {"catalog": "shop", "schema": "sales"}})
    assert pj.status_code == 202
    plan = wait(env, pj.json()["job_id"], modeller)
    pid = plan["plan_id"]
    assert plan["plan"]["counts"]["create"] >= 1 and not wh.statements       # a plan writes nothing
    assert c.post(f"/api/plans/{pid}/apply", headers=deployer).status_code == 409      # not approved yet
    assert c.post(f"/api/plans/{pid}/approve", headers=modeller).status_code == 403    # modellers can't approve
    assert c.post(f"/api/plans/{pid}/approve", headers=deployer).json()["status"] == "approved"
    aj = c.post(f"/api/plans/{pid}/apply", headers=deployer)
    out = wait(env, aj.json()["job_id"], deployer)
    assert out["result"]["ok"] and "shop.sales.order_metrics" in wh.views
    deps = c.get("/api/deployments?model=sales", headers=ADMIN).json()
    assert deps[0]["ok"] and deps[0]["deployed_by"] == "d@example.com"
    assert c.get(f"/api/plans/{pid}", headers=ADMIN).json()["status"] == "applied"
    # planning the same version again finds nothing to change
    again = wait(env, c.post("/api/plans", headers=modeller, json={
        "model": "sales", "version": v, "connection_id": cid, "target": {"catalog": "shop", "schema": "sales"}}).json()["job_id"], modeller)
    assert set(again["plan"]["counts"]) == {"unchanged"}
    actions = [a["action"] for a in c.get("/api/audit", headers=ADMIN).json()]
    for a in ("scan", "save", "plan", "approve", "apply"):
        assert a in actions


def test_stale_plan_is_refused_at_apply(env):
    c, wh = env["client"], env["wh"]
    cid = _connection(c)
    res = wait(env, c.post("/api/scans", headers=ADMIN, json={"connection_id": cid, "schemas": ["shop.sales"],
                                                              "options": {"profile": False}}).json()["job_id"])
    v = c.post("/api/models/sales", headers=ADMIN, json={"onto": res["onto"], "message": "scan"}).json()["version"]["id"]
    pid = wait(env, c.post("/api/plans", headers=ADMIN, json={"model": "sales", "version": v, "connection_id": cid,
                                                              "target": {"catalog": "shop", "schema": "sales"}}).json()["job_id"])["plan_id"]
    c.post(f"/api/plans/{pid}/approve", headers=ADMIN)
    wh.volumes.add("semantic_models")                       # someone changes the target after approval
    jid = c.post(f"/api/plans/{pid}/apply", headers=ADMIN).json()["job_id"]
    run_jobs(env)
    j = c.get(f"/api/jobs/{jid}", headers=ADMIN).json()
    assert j["status"] == "failed" and "approved" in j["error"]
    assert c.get(f"/api/plans/{pid}", headers=ADMIN).json()["status"] == "stale"
    assert not wh.statements


def test_four_eyes_rule(env):
    env["settings"].four_eyes = True
    c = env["client"]
    cid = _connection(c)
    res = wait(env, c.post("/api/scans", headers=ADMIN, json={"connection_id": cid, "schemas": ["shop.sales"],
                                                              "options": {"profile": False}}).json()["job_id"])
    v = c.post("/api/models/sales", headers=ADMIN, json={"onto": res["onto"], "message": "scan"}).json()["version"]["id"]
    d = H(id_token("d@example.com", ["deployer"]))
    pid = wait(env, c.post("/api/plans", headers=d, json={"model": "sales", "version": v, "connection_id": cid,
                                                          "target": {"catalog": "shop", "schema": "sales"}}).json()["job_id"], d)["plan_id"]
    assert c.post(f"/api/plans/{pid}/approve", headers=d).status_code == 403
    assert c.post(f"/api/plans/{pid}/approve", headers=ADMIN).status_code == 200


def test_run_as_user_needs_the_token_and_never_stores_it(env):
    c = env["client"]
    cid = _connection(c, scan="user", deploy="user")
    body = {"connection_id": cid, "schemas": ["shop.sales"], "options": {"profile": False}}
    assert c.post("/api/scans", headers=ADMIN, json=body).status_code == 400
    r = c.post("/api/scans", headers={**ADMIN, "X-Databricks-Token": "user-secret-token"}, json=body)
    assert r.json()["runs_as"] == "user"
    jid = r.json()["job_id"]
    # an out-of-api worker never picks it up
    assert Worker(env["svc"], api_worker=False).run_once() is False
    wait(env, jid)
    assert ("scan", "user-secret-token") in env["seen"]
    with env["svc"].engine.connect() as conn:
        dump = "\n".join(str(r) for t in ("jobs", "audit") for r in conn.exec_driver_sql(f"SELECT * FROM {t}"))
    assert "user-secret-token" not in dump


def test_cancel_a_queued_job(env):
    c = env["client"]
    data = base64.b64encode((ROOT / "samples" / "hr.db").read_bytes()).decode()
    jid = c.post("/api/scans", headers=ADMIN, json={"file": {"name": "hr.db", "content_base64": data}}).json()["job_id"]
    assert c.post(f"/api/jobs/{jid}/cancel", headers=ADMIN).json()["status"] == "cancelled"
    assert env["worker"].run_once() is False
