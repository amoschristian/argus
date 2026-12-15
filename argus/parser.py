"""Pure parsing of a reviewer run: its stdout, and the JSON block it ends with.

No I/O here. `extract_text` turns `opencode run --format json` NDJSON into the
assistant's prose, `extract_usage` sums the cost and tokens of the same stream,
`extract_text_claude` / `extract_usage_claude` do the same for the
`claude -p --output-format stream-json` stream, and `parse_review` turns that prose into the fields the board stores. A
malformed review is data, not an exception: `ParseResult.ok` is false and the
caller records `parse_failed`.

Findings are read from the prose report, verbatim: the model's JSON copy of them
was a compressed rewrite (titles shortened, failure text condensed, file:line
references dropped). The JSON block is metadata only; `parse_prose_findings` is
the source of truth and the JSON `findings` array is a fallback for reviews
written before prompt v2.
"""

import json
import re
from dataclasses import dataclass

RISK_BY_NAME = {"low": "Low", "medium": "Medium", "high": "High"}
SEVERITY_BY_NAME = {
    "security": "Security",
    "critical": "Critical",
    "major": "Major",
}
BLOCKING_SEVERITIES = ("Security", "Critical")
SEVERITY_ORDER = {"Security": 0, "Critical": 1, "Major": 2}
OTHER_SEVERITY_ORDER = 99

# ── NDJSON → text ─────────────────────────────────────────────────

# Event part types that carry no assistant prose. Their payloads (tool inputs,
# reasoning, timings) must never leak into the review text.
SKIP_EVENT_TYPES = frozenset(
    {
        "tool",
        "tool_use",
        "tool-use",
        "tool_call",
        "tool-call",
        "tool_result",
        "tool-result",
        "reasoning",
        "thinking",
        "step-start",
        "step_start",
        "step-finish",
        "step_finish",
        "file",
        "patch",
        "error",
    }
)
# Inside a message/part, these keys are tool input, reasoning or bookkeeping.
SKIP_KEYS = frozenset(
    {
        "input",
        "state",
        "metadata",
        "reasoning",
        "thinking",
        "tokens",
        "time",
        "cost",
    }
)
TEXT_KEYS = ("text", "content")


def _collect_text(node, found: list[str]) -> None:
    if isinstance(node, dict):
        kind = str(node.get("type") or "").strip().lower()
        if kind in SKIP_EVENT_TYPES:
            return
        for key, value in node.items():
            if key in SKIP_KEYS:
                continue
            if key in TEXT_KEYS and isinstance(value, str):
                found.append(value)
            else:
                _collect_text(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_text(item, found)


def extract_text(events_text: str) -> str:
    """Concatenate the assistant text parts of NDJSON events.

    Unparseable lines, tool events and reasoning are ignored. If the stream
    holds no assistant text (a plain `--format default` run, say), the raw
    stdout is returned instead.
    """
    found: list[str] = []
    for line in (events_text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(event, (dict, list)):
            _collect_text(event, found)

    parts = [part.strip("\n") for part in found if part.strip()]
    if not parts:
        return events_text or ""
    return "\n".join(parts)


# ── NDJSON → usage ────────────────────────────────────────────────

# opencode reports the cost and token count of each model call on its
# `step-finish` part. Those numbers are the only trustworthy attribution of a
# run's cost: the provider console mixes every other client on the account.
STEP_FINISH_TYPES = frozenset({"step-finish", "step_finish"})
TOKEN_KEYS = ("input", "output", "reasoning")
CACHE_KEYS = ("read", "write")
COST_DECIMALS = 6


def _kind(node) -> str:
    if not isinstance(node, dict):
        return ""
    return str(node.get("type") or "").strip().lower()


def _int(value) -> int:
    """A token count, whatever the stream sent. Anything odd counts as zero."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _step_finish(event) -> dict | None:
    """The step-finish payload of one NDJSON event, or None.

    opencode nests the part as `{"type": "step_finish", "part": {...}}`, but the
    probe streams have also carried the part itself at the top level, so both
    shapes are accepted. `cost`/`tokens` sit inside the part; when the part is
    nested and the numbers ended up on the event instead, they are read there.
    """
    if not isinstance(event, dict):
        return None
    part = event.get("part")
    if _kind(part) in STEP_FINISH_TYPES:
        payload = dict(part)
        for key in ("cost", "tokens"):
            if key not in payload and key in event:
                payload[key] = event[key]
        return payload
    if _kind(event) in STEP_FINISH_TYPES:
        return event
    return None


def extract_usage(stdout: str) -> dict:
    """Sum the model usage of every step-finish event in an NDJSON stream.

    A run that made two model calls reports two step-finish lines, so the
    figures are sums. Missing keys count as zero and unparseable lines are
    ignored: a stream with no step-finish event (a plain `--format default`
    run, or a build that reports no usage) simply returns zeros. Never raises.
    """
    cost = 0.0
    tokens = dict.fromkeys(TOKEN_KEYS + CACHE_KEYS, 0)
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        payload = _step_finish(event)
        if payload is None:
            continue
        cost += _float(payload.get("cost"))
        raw_tokens = payload.get("tokens")
        if not isinstance(raw_tokens, dict):
            continue
        for key in TOKEN_KEYS:
            tokens[key] += _int(raw_tokens.get(key))
        cache = raw_tokens.get("cache")
        if isinstance(cache, dict):
            for key in CACHE_KEYS:
                tokens[key] += _int(cache.get(key))
    return {
        "cost_usd": round(cost, COST_DECIMALS),
        "tokens": {
            "input": tokens["input"],
            "output": tokens["output"],
            "reasoning": tokens["reasoning"],
            "cache_read": tokens["read"],
            "cache_write": tokens["write"],
        },
    }


# ── Claude Code stream-json → text and usage ──────────────────────

# `claude -p --output-format stream-json --verbose` prints one JSON object per
# line: a `system` init, one `assistant` event per model message (its
# `message.content` holds `text`, `thinking` and `tool_use` blocks), `user`
# events carrying tool results, and a final `result` event with the run's
# `total_cost_usd` and aggregate `usage`.


def _claude_events(stdout: str):
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(event, dict):
            yield event


def extract_text_claude(stdout: str) -> str:
    """The assistant's prose from a Claude Code stream-json run.

    Only `text` blocks of `assistant` events count: tool calls, thinking and
    tool results never reach the review. The final `result` event repeats the
    last message, so it is used only when no assistant text was seen (a stream
    cut short, or a run that printed plain text). Never raises.
    """
    found: list[str] = []
    result_text = ""
    for event in _claude_events(stdout):
        kind = _kind(event)
        if kind == "assistant":
            message = event.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, str):
                found.append(content)
            elif isinstance(content, list):
                for block in content:
                    if _kind(block) == "text" and isinstance(block.get("text"), str):
                        found.append(block["text"])
        elif kind == "result" and isinstance(event.get("result"), str):
            result_text = event["result"]
    parts = [part.strip("\n") for part in found if part.strip()]
    if parts:
        return "\n".join(parts)
    if result_text.strip():
        return result_text
    return stdout or ""


def _claude_tokens(usage: dict) -> dict:
    details = usage.get("output_tokens_details")
    reasoning = _int(details.get("thinking_tokens")) if isinstance(details, dict) else 0
    return {
        "input": _int(usage.get("input_tokens")),
        "output": _int(usage.get("output_tokens")),
        "reasoning": reasoning,
        "cache_read": _int(usage.get("cache_read_input_tokens")),
        "cache_write": _int(usage.get("cache_creation_input_tokens")),
    }


def extract_usage_claude(stdout: str) -> dict:
    """Cost and tokens of a Claude Code stream-json run, in `extract_usage`'s shape.

    The `result` event holds the exact `total_cost_usd` and the run's aggregate
    usage. Without one (the run was killed at the timeout) the tokens are summed
    from the assistant messages seen so far, once per message id, and the cost is
    zero: unknown cost is not invented. `reasoning` is the thinking-token share
    of `output`, not an addition to it. Never raises.
    """
    cost = 0.0
    totals = dict.fromkeys(("input", "output", "reasoning", "cache_read", "cache_write"), 0)
    seen_result = False
    by_message: dict[str, dict] = {}
    for event in _claude_events(stdout):
        kind = _kind(event)
        if kind == "result":
            usage = event.get("usage")
            cost += _float(event.get("total_cost_usd"))
            if isinstance(usage, dict):
                seen_result = True
                for key, value in _claude_tokens(usage).items():
                    totals[key] += value
        elif kind == "assistant":
            message = event.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            if isinstance(usage, dict):
                by_message[str(message.get("id") or len(by_message))] = usage
    if not seen_result:
        for usage in by_message.values():
            for key, value in _claude_tokens(usage).items():
                totals[key] += value
    return {"cost_usd": round(cost, COST_DECIMALS), "tokens": totals}


# ── prose report → findings ───────────────────────────────────────

# A finding header, exactly as the self-review skill writes it. The arrow is an
# em dash; ` - ` is tolerated because models sometimes type a hyphen instead.
PROSE_HEADER_RE = re.compile(
    r"^\[(Security|Critical|Major)\]\s+(?P<location>\S.*?)\s+(?:—|-)\s+(?P<title>.+)$"
)
# The location of a file finding ends in `:<linespec>`, where a linespec is a
# line or range list: "366", "41,296", "27-34".
LOCATION_LINES_RE = re.compile(r"^(?P<file>.+?):(?P<lines>\d+(?:[-,]\d+)*)$")
# The report's sections after the findings. A body never crosses one of these.
PROSE_BOUNDARY_RE = re.compile(
    r"^(?:Ticket|Tests:|Self-review:|Risk:|Not verified:|Reviewed:|Verification|##|---)"
)
# Prompt-v5 finding sections. A label must be followed by a colon (plus an
# optional `?` for "When does it happen?"), or stand alone on its line: a prose
# sentence that merely starts with one of the names is body text, not a label.
V5_LABEL_RE = re.compile(
    r"^(?P<name>Technical evidence|When does it happen|Root cause|Summary|Impact)"
    r"(?:\s*:\s*|\s*\?\s*:?\s*|\s*$)(?P<rest>.*)$"
)
# The pre-v5 labels always carry their colon, exactly as before.
LEGACY_LABEL_RE = re.compile(r"^(?P<name>Failure|Fix)\s*:\s*(?P<rest>.*)$")


def _section_label(line: str) -> re.Match | None:
    return LEGACY_LABEL_RE.match(line) or V5_LABEL_RE.match(line)


SECTION_MODE_BY_LABEL = {
    "Summary": "summary",
    "When does it happen": "when",
    "Root cause": "root_cause",
    "Impact": "impact",
    "Technical evidence": "evidence",
    "Failure": "evidence",
    "Fix": "fix",
}
# Modes whose body is a bullet or numbered list rather than one paragraph.
LIST_MODES = frozenset({"when", "root_cause", "impact"})
# Any of these labels makes the finding structured; `Failure:` alone stays
# legacy so reports written before v5 keep their old shape.
STRUCTURED_LABELS = frozenset(
    {"Summary", "When does it happen", "Root cause", "Impact", "Technical evidence"}
)
LIST_MARKER_RE = re.compile(r"^(?:[-•*]|\d+\s*[.)])\s*")


def _split_location(location: str) -> tuple[str | None, str | None]:
    """`path:41,296` → ("path", "41,296"); a bare location keeps its name."""
    if not location:
        return None, None
    match = LOCATION_LINES_RE.match(location)
    if match is None:
        return location, None
    return match.group("file"), match.group("lines")


def _split_body(lines: list[str]) -> tuple[str, str, dict]:
    """Split a finding body into its failure, fix and structured sections.

    The strip is label-only: lines are joined with one space and nothing is
    shortened or reworded. A body written before prompt v5 has no section
    labels; it keeps the legacy split — everything up to `Fix:` is failure, a
    body with neither label is all failure — and the third element is empty.
    A body with any v5 label gains the section keys, with `failure` carrying
    the Technical evidence (or, failing that, the other sections joined).
    """
    plain: list[str] = []
    paragraphs = {"summary": [], "evidence": [], "fix": []}
    lists: dict[str, list[str]] = {"when": [], "root_cause": [], "impact": []}
    structured = False
    mode = "plain"

    def add(text: str) -> None:
        if not text:
            return
        if mode in LIST_MODES:
            item = LIST_MARKER_RE.sub("", text).strip()
            if not item:
                return
            lists[mode].append(item)
        elif mode in paragraphs:
            paragraphs[mode].append(text)

    for line in lines:
        match = _section_label(line)
        if match is None:
            if mode in LIST_MODES and line:
                # A marker starts a new item; anything else is a wrapped
                # continuation of the item above it.
                if lists[mode] and not LIST_MARKER_RE.match(line):
                    lists[mode][-1] = f"{lists[mode][-1]} {line.strip()}"
                else:
                    add(line)
            elif mode == "plain":
                plain.append(line)
            else:
                add(line)
            continue
        mode = SECTION_MODE_BY_LABEL[match.group("name")]
        if match.group("name") in STRUCTURED_LABELS:
            structured = True
        add(match.group("rest").strip())

    if not structured:
        if not paragraphs["evidence"] and not paragraphs["fix"]:
            return " ".join(plain), "", {}
        return " ".join(paragraphs["evidence"]), " ".join(paragraphs["fix"]), {}

    summary = " ".join(paragraphs["summary"])
    evidence = " ".join(paragraphs["evidence"])
    fix = " ".join(paragraphs["fix"])
    failure = evidence or " ".join(
        part
        for part in [summary, *lists["when"], *lists["root_cause"], *lists["impact"]]
        if part
    )
    return failure, fix, {
        "summary": summary,
        "when": lists["when"],
        "root_cause": lists["root_cause"],
        "impact": lists["impact"],
        "evidence": evidence,
    }


def parse_prose_findings(text: str) -> list[dict] | None:
    """Every finding in the prose report, as the board stores them.

    None means the report has no finding headers at all — the caller cannot
    tell a clean review from a format drift, so it decides. The strings are
    verbatim apart from label stripping, whitespace collapse and the location
    split; nothing is shortened or reworded.
    """
    lines = [line.strip() for line in (text or "").splitlines()]
    headers = [
        index for index, line in enumerate(lines) if PROSE_HEADER_RE.match(line)
    ]
    if not headers:
        return None

    findings: list[dict] = []
    for position, start in enumerate(headers):
        match = PROSE_HEADER_RE.match(lines[start])
        assert match is not None  # headers were collected with the same regex
        file_name, line_spec = _split_location(match.group("location").strip())

        body: list[str] = []
        stop = headers[position + 1] if position + 1 < len(headers) else len(lines)
        for line in lines[start + 1:stop]:
            if PROSE_BOUNDARY_RE.match(line):
                break
            if line:
                body.append(line)
        failure, fix, sections = _split_body(body)

        finding = {
            "severity": match.group(1),
            "file": file_name,
            "lines": line_spec,
            "title": match.group("title").strip(),
            "failure": failure,
            "fix": fix,
        }
        finding.update(sections)
        findings.append(finding)
    return findings


# ── JSON block → normalized review ────────────────────────────────

FENCE_RE = re.compile(r"```json\b[^\n]*\r?\n(.*?)```", re.IGNORECASE | re.DOTALL)

# A review block carries metadata, or (before prompt v2) its findings too.
PAYLOAD_KEYS = frozenset(
    {
        "reviewed_sha", "risk", "risk_reason", "uat", "findings",
        "ticket_gaps", "tests", "not_verified",
    }
)


def _is_review_payload(payload) -> bool:
    return isinstance(payload, dict) and any(key in payload for key in PAYLOAD_KEYS)


@dataclass(frozen=True)
class ParseResult:
    """A parse either produced a normalized review or it did not."""

    ok: bool
    data: dict | None
    findings_source: str = "none"  # "prose", "json" or "none"


def _text(value) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


def _enum(value, mapping: dict[str, str]) -> str | None:
    name = _text(value).strip().lower()
    return mapping.get(name)


def _first_sentence(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    line = text.splitlines()[0].strip()
    sentence = line.split(". ", 1)[0].strip().rstrip(".")
    return sentence or line


def _text_list(value) -> list[str]:
    """A list of stripped, non-empty strings; anything else becomes []."""
    if not isinstance(value, list):
        return []
    return [text for text in (_text(item).strip() for item in value) if text]


def _normalize_finding(item) -> dict | None:
    if not isinstance(item, dict):
        return None
    failure = _text(item.get("failure")).strip()
    raw_title = _text(item.get("title")).strip()
    title = raw_title or _first_sentence(failure) or "Finding"

    severity_raw = _text(item.get("severity")).strip()
    severity = SEVERITY_BY_NAME.get(severity_raw.lower(), severity_raw)

    file_value = item.get("file")
    if file_value is None:
        file_name = None
    else:
        file_name = _text(file_value).strip() or None

    lines_value = item.get("lines")
    lines = None if lines_value is None else _text(lines_value).strip() or None

    finding = {
        "severity": severity,
        "file": file_name,
        "lines": lines,
        "title": title,
        "failure": failure,
        "fix": _text(item.get("fix")).strip(),
    }
    # Structured sections are optional: a payload without them keeps the
    # pre-v5 shape, so old rows and old consumers read exactly as before.
    for key in ("summary", "evidence"):
        if key in item:
            finding[key] = _text(item.get(key)).strip()
    for key in ("when", "root_cause", "impact"):
        if key in item:
            finding[key] = _text_list(item.get(key))
    return finding


def _normalize_uat(value) -> list[str]:
    if isinstance(value, list):
        return [_text(item).strip() for item in value if _text(item).strip()]
    if isinstance(value, str):
        return [part.strip() for part in value.split(";") if part.strip()]
    return []


def _normalize_ticket_gaps(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    gaps: list[dict] = []
    for item in value:
        if isinstance(item, dict):
            gaps.append(
                {
                    "item": _text(item.get("item")).strip(),
                    "status": _text(item.get("status")).strip(),
                }
            )
        elif isinstance(item, str) and item.strip():
            gaps.append({"item": item.strip(), "status": ""})
    return gaps


def _sort_findings(findings: list[dict]) -> list[dict]:
    """Most severe first, otherwise the report's own order (stable sort)."""
    return sorted(
        findings,
        key=lambda finding: SEVERITY_ORDER.get(finding["severity"], OTHER_SEVERITY_ORDER),
    )


def _effective_risk(risk: str | None, findings: list[dict]) -> str | None:
    if any(finding["severity"] in BLOCKING_SEVERITIES for finding in findings):
        return "High"
    return risk


def normalize(payload: dict) -> dict:
    """Turn a decoded JSON block into the stored shape."""
    raw_findings = payload.get("findings")
    findings = (
        [finding for finding in (_normalize_finding(i) for i in raw_findings) if finding]
        if isinstance(raw_findings, list)
        else []
    )
    findings = _sort_findings(findings)

    risk = _enum(payload.get("risk"), RISK_BY_NAME)

    return {
        "reviewed_sha": _text(payload.get("reviewed_sha")).strip(),
        "risk": risk,
        "risk_effective": _effective_risk(risk, findings),
        "risk_reason": _text(payload.get("risk_reason")).strip(),
        "uat": _normalize_uat(payload.get("uat")),
        "findings": findings,
        "ticket_gaps": _normalize_ticket_gaps(payload.get("ticket_gaps")),
        "tests": _text(payload.get("tests")).strip(),
        "not_verified": _text(payload.get("not_verified")).strip(),
    }


def _from_fences(text: str) -> dict | None:
    for match in reversed(FENCE_RE.findall(text or "")):
        try:
            payload = json.loads(match.strip())
        except (json.JSONDecodeError, TypeError):
            continue
        if _is_review_payload(payload):
            return payload
    return None


def _from_braces(text: str) -> dict | None:
    """Last resort: find the outermost object that carries review metadata."""
    best: dict | None = None
    best_end = -1
    decoder = json.JSONDecoder()
    for index, char in enumerate(text or ""):
        if char != "{":
            continue
        try:
            payload, end = decoder.raw_decode(text, index)
        except (json.JSONDecodeError, ValueError):
            continue
        if _is_review_payload(payload) and end > best_end:
            best, best_end = payload, end
    return best


def parse_review(text: str) -> ParseResult:
    """Take findings from the prose and the rest from the JSON block. Never raises.

    Findings precedence: the prose report wins whenever it has finding headers.
    The JSON `findings` array is only a fallback for reviews written before
    prompt v2. If the prose has findings but the metadata block is missing, the
    result is still ok with an empty risk — a review whose findings parsed is
    more useful on the board than a `parse_failed` row showing only raw text.
    """
    prose_findings = parse_prose_findings(text)
    payload = _from_fences(text) or _from_braces(text)

    if payload is None:
        if prose_findings:
            data = normalize({})
            data["findings"] = _sort_findings(prose_findings)
            data["risk_effective"] = _effective_risk(data["risk"], data["findings"])
            return ParseResult(ok=True, data=data, findings_source="prose")
        return ParseResult(ok=False, data=None, findings_source="none")

    data = normalize(payload)
    if prose_findings is not None and (prose_findings or not data["findings"]):
        data["findings"] = _sort_findings(prose_findings)
        data["risk_effective"] = _effective_risk(data["risk"], data["findings"])
        source = "prose"
    else:
        source = "json" if data["findings"] else "none"
    return ParseResult(ok=True, data=data, findings_source=source)
