"""Stage 1 and 2: read user stories into access rules, and flag unclear acceptance criteria.

Two readers produce the same output:
* "claude" / "openai": the configured AI provider (gatecheck/llm.py) reads free-text stories and
  returns rules and questions (structured output).
* "heuristic": a built-in sentence parser for stories written as "<Roles> can/cannot <action> ...".
  It needs no network, so demos and CI are repeatable.

A rule says who may do what, under which conditions:
    {"id": "R-04", "story": "US-02", "text": "...", "action": "approve", "endpoint": "POST /api/reports/{report_id}/approve",
     "roles": ["manager"], "effect": "allow", "tenant": "own", "author": "any", "state": "submitted"}
A question is an unclear criterion that QA must answer before it can be automated.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal, Optional

ACTION_WORDS = {
    "create": "create", "write": "create", "add": "create",
    "submit": "submit",
    "approve": "approve",
    "read": "get", "view": "get", "see": "get", "open": "get",
    "list": "list",
    "delete": "delete", "update": "update", "edit": "update",
}
SENSITIVE_ACTIONS = {"approve", "reject", "publish", "pay", "sign", "release"}
VAGUE_TERMS = {
    "appropriate": "Who exactly counts as \"{term}\"? The criterion names no role or organization, so it cannot be tested.",
    "relevant": "Which users count as \"{term}\"? The criterion cannot be tested until this is defined.",
    "quickly": "\"{term}\" has no measurable target, and it describes speed rather than access. Should it be a security test?",
    "timely": "\"{term}\" has no measurable target. Should it be a security test?",
    "as needed": "\"{term}\" does not say who decides. Who may do this?",
    "etc": "The list ends with \"{term}\", so the full set of cases is unknown.",
}


# ----------------------------------------------------------------------------- API operations
def operations(openapi: dict[str, Any]) -> list[dict[str, Any]]:
    """Map OpenAPI operations to action words using the operationId (create_report_... -> create)."""
    ops = []
    for path, methods in (openapi.get("paths") or {}).items():
        for method, op in methods.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            op_id = op.get("operationId") or f"{method}_{path}"
            action = op_id.split("_")[0].lower()
            ops.append({"action": action, "method": method.upper(), "path": path, "operation_id": op_id,
                        "has_id": "{" in path, "summary": op.get("summary", "")})
    return ops


def endpoint_for(action: str, ops: list[dict[str, Any]]) -> Optional[str]:
    for op in ops:
        if op["action"] == action:
            return f"{op['method']} {op['path']}"
    return None


# ----------------------------------------------------------------------------- story parsing
def parse_stories(text: str) -> list[dict[str, Any]]:
    stories, cur = [], None
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"^#{2,3}\s+(US-\d+)\s*(.*)$", line)
        if m:
            cur = {"id": m.group(1), "title": m.group(2).strip(), "narrative": "", "criteria": []}
            stories.append(cur)
        elif cur and re.match(r"^[-*]\s+", line):
            cur["criteria"].append(re.sub(r"^[-*]\s+", "", line))
        elif cur and line and not line.lower().startswith("acceptance criteria") and not cur["narrative"]:
            cur["narrative"] = line
    return stories


def _roles_in(subject: str, known_roles: list[str]) -> list[str]:
    s = subject.lower()
    if re.search(r"\b(users|anyone|everyone|a user)\b", s):
        return ["*"]
    found = [r for r in known_roles if re.search(rf"\b{r}s?\b", s)]
    return found or ["*"]


def _qualifiers(s: str) -> dict[str, str]:
    q = {"tenant": "any", "author": "any", "state": "any"}
    if re.search(r"(another|other|a different) organi[sz]ation", s):
        q["tenant"] = "other"
    elif re.search(r"(their own|same|own) organi[sz]ation", s):
        q["tenant"] = "own"
    if re.search(r"(someone else|another user|other users?) (wrote|created|authored)|written by someone else|created by someone else", s):
        q["author"] = "other"
    elif re.search(r"they (created|wrote|authored)|their own reports?|own drafts?", s):
        q["author"] = "self"
    m = re.search(r"\b(submitted|draft|approved)\b (reports?|records?)", s)
    if m:
        q["state"] = m.group(1)
    return q


def heuristic_read(text: str, known_roles: list[str], ops: list[dict[str, Any]]) -> dict[str, Any]:
    rules: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    unparsed: list[dict[str, str]] = []
    for story in parse_stories(text):
        for crit in story["criteria"]:
            s = crit.lower().rstrip(".")
            vague = next((t for t in VAGUE_TERMS if re.search(rf"\b{re.escape(t)}\b", s)), None)
            if vague:
                questions.append(_vague_question(story["id"], crit, vague))
                continue
            # "A report must be submitted before it can be approved"
            m = re.search(r"must be (\w+) before it can be (\w+)", s)
            if m:
                action = _action_from_participle(m.group(2))
                prev_state = {"submitted": "draft", "approved": "submitted"}.get(m.group(1), "draft")
                if action:
                    rules.append(dict(_rule(story["id"], crit, action, ["*"], "deny", ops, state=prev_state), kind="state"))
                    continue
            m = re.match(r"^(.*?)\b(can|may|cannot|can't|must not|may not)\b\s+(.*)$", s)
            if not m:
                unparsed.append({"story": story["id"], "text": crit})
                continue
            subject, verb, rest = m.groups()
            action = next((ACTION_WORDS[w] for w in re.findall(r"[a-z]+", rest) if w in ACTION_WORDS), None)
            if not action:
                unparsed.append({"story": story["id"], "text": crit})
                continue
            effect = "allow" if verb in ("can", "may") else "deny"
            rule = _rule(story["id"], crit, action, _roles_in(subject, known_roles), effect, ops, **_qualifiers(s))
            rules.append(rule)
            if effect == "allow" and action in SENSITIVE_ACTIONS and rule["author"] == "any":
                questions.append(_sod_question(story["id"], crit, rule))
    _number(rules, "R")
    _number(questions, "Q")
    return {"rules": rules, "questions": questions, "unparsed": unparsed, "source": "heuristic"}


def _action_from_participle(word: str) -> Optional[str]:
    """approved -> approve, submitted -> submit, created -> create."""
    for cut in (0, 1, 2, 3):
        base = word[:-cut] if cut else word
        if base in ACTION_WORDS:
            return ACTION_WORDS[base]
    return None


def _rule(story: str, text: str, action: str, roles: list[str], effect: str, ops, tenant="any", author="any", state="any") -> dict[str, Any]:
    return {"id": "", "story": story, "text": text, "action": action, "endpoint": endpoint_for(action, ops),
            "roles": roles, "effect": effect, "tenant": tenant, "author": author, "state": state, "source": "story"}


def _sod_question(story: str, crit: str, rule: dict[str, Any]) -> dict[str, Any]:
    who = " and ".join(r + "s" for r in rule["roles"]) if rule["roles"] != ["*"] else "users"
    return {
        "id": "", "story": story, "criterion": crit, "kind": "separation_of_duties",
        "question": f"Can {who} {rule['action']} a record they created themselves? The criterion does not say.",
        "options": [
            {"label": "No: the approver must not be the author", "adds_rule": {
                "action": rule["action"], "roles": rule["roles"], "effect": "deny", "tenant": "own",
                "author": "self", "state": rule["state"]}},
            {"label": "Yes: authors may approve their own work", "adds_rule": None},
        ],
    }


def _vague_question(story: str, crit: str, term: str) -> dict[str, Any]:
    q = {"id": "", "story": story, "criterion": crit, "kind": "vague",
         "question": VAGUE_TERMS[term].format(term=term)}
    if term in ("appropriate", "relevant"):
        q["options"] = [
            {"label": "Signed-in users in the same organization only", "adds_rule": {
                "action": "get", "roles": ["*"], "effect": "allow", "tenant": "own", "author": "any", "state": "approved"}},
            {"label": "Not testable yet: send back to the product owner", "adds_rule": None},
        ]
    else:
        q["options"] = [
            {"label": "Not a security rule: exclude from security tests", "adds_rule": None},
            {"label": "Send back to the product owner for a measurable target", "adds_rule": None},
        ]
    return q


def _number(items: list[dict[str, Any]], prefix: str) -> None:
    for i, it in enumerate(items, 1):
        it["id"] = f"{prefix}-{i:02d}"


# ----------------------------------------------------------------------------- Claude reader
SYSTEM_PROMPT = """You turn software user stories into testable access-control rules for a security QA team.

For every acceptance criterion that says who may or may not do something, output one rule:
- action: one of the API actions listed in <api_actions>, chosen by meaning.
- roles: role names from <roles>, or ["*"] when it applies to every signed-in user.
- effect: "allow" or "deny".
- tenant: "own" (same organization only), "other" (another organization), or "any".
- author: "self" (the record's own author), "other" (someone else's record), or "any".
- state: the record state the rule needs ("draft", "submitted", "approved") or "any".

Do not guess. When a criterion is vague (no clear role, no measurable outcome) or leaves a security-relevant
case open (for example, whether an approver may approve their own work), output a question instead of a rule,
with two to three answer options. An option may add one rule; use null when it adds none.
Quote the criterion text exactly in "text" or "criterion"."""


def _ai_models():
    from pydantic import BaseModel

    class RuleOut(BaseModel):
        story: str
        text: str
        action: str
        roles: list[str]
        effect: Literal["allow", "deny"]
        tenant: Literal["own", "other", "any"]
        author: Literal["self", "other", "any"]
        state: str

    class AddsRule(BaseModel):
        action: str
        roles: list[str]
        effect: Literal["allow", "deny"]
        tenant: Literal["own", "other", "any"]
        author: Literal["self", "other", "any"]
        state: str

    class OptionOut(BaseModel):
        label: str
        adds_rule: Optional[AddsRule]

    class QuestionOut(BaseModel):
        story: str
        criterion: str
        kind: Literal["separation_of_duties", "vague", "missing_case"]
        question: str
        options: list[OptionOut]

    class ReadOut(BaseModel):
        rules: list[RuleOut]
        questions: list[QuestionOut]

    return ReadOut


def ai_read(text: str, known_roles: list[str], ops: list[dict[str, Any]], ai_cfg: dict[str, Any],
            provider: str) -> Optional[dict[str, Any]]:
    """Ask the configured AI provider (Claude or GPT, see gatecheck/llm.py) to read the stories."""
    from .. import llm

    actions = sorted({o["action"] for o in ops})
    user_msg = (f"<roles>{json.dumps(known_roles)}</roles>\n<api_actions>{json.dumps(actions)}</api_actions>\n"
                f"<user_stories>\n{text}\n</user_stories>")
    result = llm.structured(provider, SYSTEM_PROMPT, user_msg, _ai_models(), ai_cfg)
    if result is None:
        return None
    out, source = result
    rules = []
    for r in out["rules"]:
        if r["action"] not in actions:
            continue
        rule = _rule(r["story"], r["text"], r["action"], r["roles"], r["effect"], ops,
                     tenant=r["tenant"], author=r["author"], state=r["state"])
        rules.append(rule)
    questions = [dict(q, id="") for q in out["questions"]]
    _number(rules, "R")
    _number(questions, "Q")
    return {"rules": rules, "questions": questions, "unparsed": [], "source": source}


# ----------------------------------------------------------------------------- entry point
def read_requirements(text: str, roles_doc: dict[str, Any], openapi: dict[str, Any], mode: str = "auto",
                      ai_cfg: Optional[dict[str, Any]] = None, cache_path: Optional[Path] = None) -> dict[str, Any]:
    known_roles = list((roles_doc.get("roles") or {}).keys())
    ops = operations(openapi)
    from .. import llm

    ai_cfg = ai_cfg or {}
    provider = llm.choose(mode, ai_cfg) if mode not in ("heuristic", "off", "template") else None
    if provider:
        model = llm.provider_cfg(ai_cfg, provider)["model"]
        key = hashlib.sha1(json.dumps([provider, model, text, known_roles, [o["action"] for o in ops]],
                                      sort_keys=True).encode()).hexdigest()
        cache = json.loads(cache_path.read_text()) if cache_path and cache_path.exists() else {}
        result = cache.get(key) or ai_read(text, known_roles, ops, ai_cfg, provider)
        if result:
            if cache_path is not None and key not in cache:
                cache[key] = result
                cache_path.write_text(json.dumps(cache, indent=2))
            return result
        result = heuristic_read(text, known_roles, ops)
        result["note"] = f"{'Claude' if provider == 'anthropic' else 'GPT'} was unavailable (run: gatecheck ai-status); used the built-in reader."
        return result
    return heuristic_read(text, known_roles, ops)


def apply_answers(read: dict[str, Any], answers: dict[str, int], ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rules added by QA's answers to questions."""
    added = []
    for q in read["questions"]:
        idx = answers.get(q["id"])
        if idx is None or idx >= len(q.get("options", [])):
            continue
        add = q["options"][idx].get("adds_rule")
        if add:
            rule = _rule(q["story"], f"{q['criterion']} (QA answer to {q['id']}: {q['options'][idx]['label']})",
                         add["action"], add["roles"], add["effect"], ops,
                         tenant=add["tenant"], author=add["author"], state=add["state"])
            rule["id"] = "R" + q["id"]          # RQ-01: stable even when other answers change
            rule["source"] = f"answer:{q['id']}"
            added.append(rule)
    return added
