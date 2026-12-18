"""Stage 3: turn access rules into positive and negative test cases.

The generator is plain code, not AI: the same rules always give the same cases, with the
same IDs, so QA review decisions survive regeneration.

A case is a list of steps run as different test users:
    setup steps   create the records the test needs (must succeed, or the case is inconclusive)
    control steps show the request works for a legitimate user
    the test step the request whose result decides pass or fail
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

from .requirements import SENSITIVE_ACTIONS

EXPECT = {
    "allow": "2xx",
    "deny": [401, 403, 404],
    "deny_state": [400, 403, 404, 409, 422],
    "invalid": [400, 422],
    "session": [401, 403],
    "safe": "rejected, or accepted without the protected values",
}
VERBS = {"create": "creates", "submit": "submits", "approve": "approves", "get": "reads", "list": "lists",
         "update": "updates", "delete": "deletes"}


class Generator:
    def __init__(self, cfg: dict[str, Any], ops: list[dict[str, Any]], rules: list[dict[str, Any]]):
        self.cfg = cfg
        self.ops = ops
        self.rules = rules
        self.ids = cfg.get("identities", {})
        self.tenants = sorted({i["tenant"] for i in self.ids.values()})
        self.roles = list(dict.fromkeys(i["role"] for i in self.ids.values()))
        self.res = cfg.get("resource", {})
        self.cases: dict[str, dict[str, Any]] = {}

    # ------------------------------------------------------------------ helpers
    def who(self, role: str, tenant: str, exclude: tuple[str, ...] = ()) -> Optional[str]:
        for name, i in self.ids.items():
            if name in exclude or i["tenant"] != tenant:
                continue
            if role in ("*", i["role"]):
                return name
        return None

    def pick_author(self, tenant: str, state: str, exclude: tuple[str, ...] = (),
                    allow_self_fallback: bool = False) -> Optional[str]:
        """A record author in this organization for whom the record can reach `state` without self-approval."""
        candidates = [n for n, i in self.ids.items() if i["tenant"] == tenant and n not in exclude]
        if state == "approved":
            approvable = lambda n: any(self.who(r, tenant, (n,)) for r in self.allowed_roles("approve"))
            for n in candidates:
                if approvable(n):
                    return n
            if not allow_self_fallback:
                return candidates[0] if candidates else None
            # nobody else's record can be approved here, so use the actor's own record
            for n in exclude:
                if n in self.ids and self.ids[n]["tenant"] == tenant and approvable(n):
                    return n
        return candidates[0] if candidates else None

    def op(self, action: str) -> Optional[tuple[str, str]]:
        for o in self.ops:
            if o["action"] == action:
                return o["method"], re.sub(r"\{[^}]+\}", "{rid}", o["path"])
        return None

    def allowed_roles(self, action: str) -> list[str]:
        roles: list[str] = []
        for r in self.rules:
            if r["action"] == action and r["effect"] == "allow":
                roles += self.roles if r["roles"] == ["*"] else r["roles"]
        return list(dict.fromkeys(roles)) or self.roles

    def needed_state(self, action: str) -> str:
        for r in self.rules:
            if r["action"] == action and r["effect"] == "allow" and r["state"] != "any":
                return r["state"]
        return "draft"

    def setup(self, author: str, state: str) -> list[dict[str, Any]]:
        create = self.op("create")
        steps = [{"as": author, "call": f"{create[0]} {create[1]}", "body": self.res.get("create", {}),
                  "save": {"rid": self.res.get("id_field", "id")}, "expect": "allow", "role": "setup",
                  "note": f"{author} creates a {self.res.get('name', 'record')}"}]
        chain = {"draft": [], "submitted": ["submit"], "approved": ["submit", "approve"]}.get(state, [])
        for action in chain:
            m, p = self.op(action)
            actor = author
            if action == "approve":
                t = self.ids[author]["tenant"]
                actor = next((self.who(r, t, (author,)) for r in self.allowed_roles("approve") if self.who(r, t, (author,))), author)
            steps.append({"as": actor, "call": f"{m} {p}", "expect": "allow", "role": "setup",
                          "note": f"{actor} {VERBS.get(action, action)} it"})
        return steps

    def add(self, *, kind: str, rule: dict[str, Any], actor: str, action: str, author: Optional[str],
            state: str, expect: str, why: str, extra_steps: Optional[list[dict[str, Any]]] = None,
            body: Any = None, check: Optional[dict[str, Any]] = None, risk: str = "medium") -> None:
        m, p = self.op(action)
        steps = list(extra_steps or [])
        if author:
            steps = self.setup(author, state) + steps
        test = {"as": actor, "call": f"{m} {p}", "expect": expect, "role": "test"}
        if body is not None:
            test["body"] = body
        if check:
            test["check"] = check
        steps.append(test)
        sig = json.dumps([action, actor, author, state, expect, body, check], sort_keys=True, default=str)
        cid = "TC-" + hashlib.sha1(sig.encode()).hexdigest()[:6].upper()
        if cid in self.cases:
            c = self.cases[cid]
            if rule["id"] not in c["rules"]:
                c["rules"].append(rule["id"])
            if rule["story"] not in c["stories"]:
                c["stories"].append(rule["story"])
            return
        self.cases[cid] = {
            "id": cid, "title": self.title(actor, action, author, state, body is not None and kind == "input"),
            "type": kind, "expect": expect, "risk": risk, "why": why,
            "rules": [rule["id"]], "stories": [rule["story"]], "endpoint": f"{m} {self.op_path(action)}",
            "actor": actor, "steps": steps,
        }

    def op_path(self, action: str) -> str:
        return next(o["path"] for o in self.ops if o["action"] == action)

    def title(self, actor: str, action: str, author: Optional[str], state: str, _input: bool) -> str:
        verb = VERBS.get(action, action)
        noun = self.res.get("name", "record")
        if author is None:
            return f"{actor} {verb} a {noun}"
        whose = "own" if author == actor else f"{author}'s"
        st = "" if state == "any" else f"{state} "
        other = " (other organization)" if self.ids[author]["tenant"] != self.ids[actor]["tenant"] else ""
        return f"{actor} {verb} {whose} {st}{noun}{other}"

    # ------------------------------------------------------------------ rules -> cases
    def from_rules(self) -> None:
        A, B = self.tenants[0], self.tenants[-1]
        for rule in self.rules:
            action = rule["action"]
            if not rule.get("endpoint") or not self.op(action):
                continue
            if action == "create":
                self.create_cases(rule, A)
            elif rule["effect"] == "allow":
                self.allow_cases(rule, A, B)
            else:
                self.deny_cases(rule, A, B)

    def create_cases(self, rule: dict[str, Any], A: str) -> None:
        if rule["effect"] != "allow":
            return
        roles = self.roles if rule["roles"] == ["*"] else rule["roles"]
        for role in roles:
            actor = self.who(role, A)
            if actor:
                self.add(kind="access", rule=rule, actor=actor, action="create", author=None, state="draft",
                         expect="allow", body=self.res.get("create", {}),
                         check={"equals": {self.tenant_key(): A}} if rule["tenant"] == "own" else None,
                         why=f"{_a(role).title()} {role} must be able to create a {self.res.get('name', 'record')}, stored in their own organization.")

    def tenant_key(self) -> str:
        return (self.cfg.get("tenant_key") or "org_id")

    def allow_cases(self, rule: dict[str, Any], A: str, B: str) -> None:
        action = rule["action"]
        roles = self.roles if rule["roles"] == ["*"] else rule["roles"]
        state = rule["state"] if rule["state"] != "any" else "draft"
        for role in roles:
            actor = self.who(role, A)
            if not actor:
                continue
            author = actor if rule["author"] == "self" else self.pick_author(A, state, (actor,), allow_self_fallback=rule["author"] == "any")
            self.add(kind="access", rule=rule, actor=actor, action=action, author=author, state=state, expect="allow",
                     why=f"Positive case: {_a(role)} {role} is allowed to {action} here, so this must succeed.")
        base_role = roles[0]
        actor = self.who(base_role, A)
        # wrong role
        if rule["roles"] != ["*"]:
            for role in [r for r in self.roles if r not in roles]:
                wrong = self.who(role, A)
                author = wrong if rule["author"] == "self" else self.pick_author(A, state, (wrong,))
                self.add(kind="access", rule=rule, actor=wrong, action=action, author=author, state=state, expect="deny",
                         risk="high" if action in SENSITIVE_ACTIONS else "medium",
                         why=f"Only {', '.join(r + 's' for r in roles)} may {action}; {_a(role)} {role} must be refused.")
        # wrong organization
        if rule["tenant"] == "own":
            outsider = self.who(base_role, B)
            owner = self.pick_author(A, state)
            self.add(kind="tenant", rule=rule, actor=outsider, action=action, author=owner, state=state, expect="deny",
                     risk="high", why=f"The rule is limited to the user's own organization; {_a(base_role)} {base_role} from another organization must be refused.")
        # someone else's record
        if rule["author"] == "self":
            author = self.pick_author(A, state, (actor,))
            self.add(kind="workflow", rule=rule, actor=actor, action=action, author=author, state=state, expect="deny",
                     why=f"Only the author may {action}; another user in the same organization must be refused.")
        # wrong state (only for actions that change a record; reads are covered by read rules)
        if rule["state"] not in ("any", "draft") and action not in ("get", "list"):
            prev = {"submitted": "draft", "approved": "submitted"}.get(rule["state"], "draft")
            author = actor if rule["author"] == "self" else self.pick_author(A, prev, (actor,))
            self.add(kind="workflow", rule=rule, actor=actor, action=action, author=author, state=prev, expect="deny_state",
                     why=f"The record must be {rule['state']} first; acting on a {prev} record must be rejected.")

    def deny_cases(self, rule: dict[str, Any], A: str, B: str) -> None:
        action = rule["action"]
        role = (self.allowed_roles(action) if rule["roles"] == ["*"] else rule["roles"])[0]
        actor_tenant = B if rule["tenant"] == "other" else A
        actor = self.who(role, actor_tenant)
        if not actor:
            return
        state = rule["state"] if rule["state"] != "any" else self.needed_state(action)
        expect = "deny_state" if is_state_rule(rule) else "deny"
        risk = "high" if rule["tenant"] == "other" or action in SENSITIVE_ACTIONS else "medium"
        kind = "tenant" if rule["tenant"] == "other" else ("workflow" if rule["author"] != "any" or rule["state"] != "any" else "access")
        if rule["author"] == "self":
            author = actor
        else:
            author = self.pick_author(A, state, (actor,))
        self.add(kind=kind, rule=rule, actor=actor, action=action, author=author, state=state, expect=expect, risk=risk,
                 why=f"Criterion: \"{rule['text']}\"")
        # a role that may never perform a sensitive action must not be able to do it on its own record either
        if rule["author"] == "any" and rule["tenant"] != "other" and action in SENSITIVE_ACTIONS and rule["roles"] != ["*"]:
            self.add(kind="workflow", rule=rule, actor=actor, action=action, author=actor, state=state, expect="deny",
                     risk="high", why=f"Self-approval: {_a(role)} {role} must not {action} their own {self.res.get('name', 'record')}.")

    # ------------------------------------------------------------------ API spec -> session and input cases
    def session_cases(self) -> None:
        listing = self.op("list") or next(((o["method"], o["path"]) for o in self.ops
                                           if o["method"] == "GET" and not o["has_id"] and o["action"] not in ("health",)), None)
        if not listing or not self.ids:
            return
        user = next(iter(self.ids))
        rule = {"id": "API-AUTH", "story": "API spec"}
        call = f"{listing[0]} {listing[1]}"
        control = [{"as": user, "call": call, "expect": "allow", "role": "control", "note": "A valid session works"}]
        variants = [
            ("anonymous", "no token", "A request with no token must be refused."),
            (f"tampered:{user}", "a tampered token", "A token that has been altered must be refused."),
            (f"expired:{user}", "an expired token", "A token past its expiry time must be refused."),
            (f"loggedout:{user}", "a token after logout", "A token must stop working once the user logs out."),
        ]
        for who, label, why in variants:
            sig = f"session|{who}|{call}"
            cid = "TC-" + hashlib.sha1(sig.encode()).hexdigest()[:6].upper()
            self.cases[cid] = {
                "id": cid, "title": f"{call} with {label}", "type": "session", "expect": "session",
                "risk": "high", "why": why, "rules": [rule["id"]], "stories": [rule["story"]],
                "endpoint": call, "actor": who,
                "steps": control + [{"as": who, "call": call, "expect": "session", "role": "test"}],
            }

    def input_cases(self, openapi: dict[str, Any]) -> None:
        create = next((o for o in self.ops if o["action"] == "create"), None)
        if not create:
            return
        schema = _request_schema(openapi, create["method"].lower(), create["path"])
        if not schema:
            return
        role = self.allowed_roles("create")[0]
        actor = self.who(role, self.tenants[0])
        base = dict(self.res.get("create", {}))
        rule = {"id": "API-SCHEMA", "story": "API spec"}
        props = schema.get("properties", {})
        for field in schema.get("required", []):
            body = {k: v for k, v in base.items() if k != field}
            self.add(kind="input", rule=rule, actor=actor, action="create", author=None, state="draft", expect="invalid",
                     body=body, why=f"`{field}` is required by the API spec; leaving it out must be rejected.")
        for field, spec in props.items():
            if spec.get("type") == "string" and field in schema.get("required", []):
                self.add(kind="input", rule=rule, actor=actor, action="create", author=None, state="draft", expect="invalid",
                         body={**base, field: 12345}, why=f"`{field}` must be text; a number must be rejected.")
            if spec.get("type") == "string" and spec.get("maxLength"):
                self.add(kind="input", rule=rule, actor=actor, action="create", author=None, state="draft", expect="invalid",
                         body={**base, field: "x" * (spec["maxLength"] + 1)},
                         why=f"`{field}` allows at most {spec['maxLength']} characters; one more must be rejected.")
        protected = self.res.get("protected_fields") or {}
        if protected:
            other = self.tenants[-1]
            forced = {k: (other if v == "{other_tenant}" else v) for k, v in protected.items()}
            self.add(kind="input", rule=rule, actor=actor, action="create", author=None, state="draft", expect="safe",
                     body={**base, **forced}, check={"forbid": forced}, risk="high",
                     why="Mass assignment (OWASP API3): a client must not be able to set " + ", ".join(f"`{k}`" for k in forced) + " when creating a record.")
        for c in self.cases.values():
            if c["type"] == "input":
                c["title"] = _input_title(c)

    def generate(self, openapi: dict[str, Any]) -> list[dict[str, Any]]:
        self.from_rules()
        self.session_cases()
        self.input_cases(openapi)
        order = {"access": 0, "tenant": 1, "workflow": 2, "session": 3, "input": 4}
        return sorted(self.cases.values(), key=lambda c: (order.get(c["type"], 9), c["rules"][0], c["title"]))


def _a(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def is_state_rule(rule: dict[str, Any]) -> bool:
    """A deny rule whose only condition is the record state ("must be submitted before it can be approved")."""
    if rule.get("kind") == "state":
        return True
    return (rule["effect"] == "deny" and rule["state"] != "any" and rule["roles"] == ["*"]
            and rule["tenant"] == "any" and rule["author"] == "any")


def _request_schema(openapi: dict[str, Any], method: str, path: str) -> Optional[dict[str, Any]]:
    op = (openapi.get("paths", {}).get(path) or {}).get(method) or {}
    content = (op.get("requestBody") or {}).get("content", {})
    schema = (content.get("application/json") or {}).get("schema") or {}
    ref = schema.get("$ref")
    if ref:
        name = ref.split("/")[-1]
        schema = openapi.get("components", {}).get("schemas", {}).get(name, {})
    return schema or None


def _input_title(c: dict[str, Any]) -> str:
    why = c["why"]
    if why.startswith("Mass assignment"):
        return f"{c['actor']} creates a record and tries to set protected fields"
    m = re.match(r"`(\w+)`", why)
    field = m.group(1) if m else "field"
    if "required" in why:
        return f"Create without required field `{field}`"
    if "must be text" in why:
        return f"Create with `{field}` of the wrong type"
    return f"Create with `{field}` over its length limit"


def generate_cases(cfg: dict[str, Any], ops: list[dict[str, Any]], rules: list[dict[str, Any]], openapi: dict[str, Any]) -> list[dict[str, Any]]:
    return Generator(cfg, ops, rules).generate(openapi)
