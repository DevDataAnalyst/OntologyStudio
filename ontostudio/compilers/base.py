"""
The compiler interface (FR-14): compile, plan, apply.

  compile  model -> artifacts (the target's own objects, as SQL or files) + loss report + pre-flight
           findings. Pure: no I/O.
  plan     artifacts against the live target -> actions (create, replace, set, drop, unchanged), each
           with the exact SQL it will run. The plan's fingerprint is what a deployer approves.
  apply    runs an approved plan. It re-plans first and refuses if the fingerprint changed, so what
           runs is always exactly what was approved (PRD: zero applies that differ from their plan).
"""
from __future__ import annotations

import abc
import hashlib
import json
from dataclasses import asdict, dataclass, field

CREATE, REPLACE, SET, DROP, UNCHANGED = "create", "replace", "set", "drop", "unchanged"
CHANGING = (CREATE, REPLACE, SET, DROP)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Artifact:
    kind: str                          # volume | comment | tag | metric_view | constraint | grant | file
    target: str                        # object name, column, or file path
    sql: str | None = None
    fallback: str | None = None
    body: str | None = None            # file text, or the metric view YAML

    @property
    def fingerprint(self) -> str:
        return sha(json.dumps([self.kind, self.target, self.sql, self.body], sort_keys=True))


@dataclass
class CompileResult:
    compiler: str
    target: dict
    artifacts: list[Artifact] = field(default_factory=list)
    loss: dict = field(default_factory=dict)
    preflight: list[str] = field(default_factory=list)     # blocking problems (FR-12)
    notes: list[str] = field(default_factory=list)

    @property
    def deployable(self) -> bool:
        return not self.preflight

    def to_dict(self) -> dict:
        d = asdict(self)
        d["deployable"] = self.deployable
        return d


@dataclass
class Action:
    op: str
    kind: str
    target: str
    sql: str | None = None
    fallback: str | None = None
    body: str | None = None
    reason: str = ""
    fingerprint: str = ""


@dataclass
class Plan:
    compiler: str
    target: dict
    model: str
    version: str
    actions: list[Action] = field(default_factory=list)
    loss: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def fingerprint(self) -> str:
        core = [[a.op, a.kind, a.target, a.sql, a.fallback, sha(a.body or "")] for a in self.actions]
        return sha(json.dumps({"target": self.target, "model": self.model, "version": self.version,
                               "actions": core}, sort_keys=True))

    def counts(self) -> dict:
        out: dict[str, int] = {}
        for a in self.actions:
            out[a.op] = out.get(a.op, 0) + 1
        return out

    def changing(self) -> list[Action]:
        return [a for a in self.actions if a.op in CHANGING]

    def script(self) -> str:
        """Every statement the apply will run, in order, for review or download."""
        parts = []
        for a in self.changing():
            if a.sql:
                parts.append(f"-- {a.op} {a.kind}: {a.target}\n{a.sql};")
            elif a.kind == "file":
                parts.append(f"-- {a.op} file: {a.target} ({len(a.body or '')} characters)")
        return "\n\n".join(parts) + ("\n" if parts else "")

    def to_dict(self) -> dict:
        return {"compiler": self.compiler, "target": self.target, "model": self.model, "version": self.version,
                "fingerprint": self.fingerprint, "counts": self.counts(), "loss": self.loss, "notes": self.notes,
                "actions": [asdict(a) for a in self.actions]}

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        return cls(compiler=d["compiler"], target=d["target"], model=d["model"], version=d["version"],
                   actions=[Action(**a) for a in d.get("actions", [])], loss=d.get("loss") or {},
                   notes=list(d.get("notes") or []))


@dataclass
class StepResult:
    op: str
    kind: str
    target: str
    status: str                        # ok | failed | skipped
    message: str = ""


@dataclass
class ApplyResult:
    plan_fingerprint: str
    ok: bool
    steps: list[StepResult] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    fingerprints: dict = field(default_factory=dict)   # target -> artifact fingerprint now live

    def to_dict(self) -> dict:
        return asdict(self)


class StalePlan(RuntimeError):
    """The target changed since the plan was approved; plan again."""


class Compiler(abc.ABC):
    kind: str = ""
    label: str = ""

    @abc.abstractmethod
    def compile(self, doc: dict, onto: dict, target: dict, version: str) -> CompileResult: ...

    @abc.abstractmethod
    def read_live(self, run, compiled: CompileResult, files=None) -> dict: ...

    @abc.abstractmethod
    def plan(self, compiled: CompileResult, live: dict, previous: dict | None = None) -> Plan: ...

    @abc.abstractmethod
    def execute(self, plan: Plan, run, files) -> ApplyResult: ...

    def apply(self, approved_fingerprint: str, compiled: CompileResult, run, files,
              previous: dict | None = None) -> tuple[Plan, ApplyResult]:
        """Re-plan against the live target and run it only if it is the plan that was approved."""
        fresh = self.plan(compiled, self.read_live(run, compiled, files), previous)
        if fresh.fingerprint != approved_fingerprint:
            raise StalePlan("The target or the model changed since this plan was approved. "
                            "Create a new plan and approve it again.")
        return fresh, self.execute(fresh, run, files)
