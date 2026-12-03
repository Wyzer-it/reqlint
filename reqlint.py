#!/usr/bin/env python3
"""reqlint — a small linter for ambiguous/weak language and EARS structure in requirements text.

Checks each requirement line against common ambiguity patterns from
requirements-writing practice, and against the structure of the EARS
(Easy Approach to Requirements Syntax) templates introduced by Mavin et al.
(RE'09). Pure rule-based, no dependencies, no network.
"""
import argparse
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from typing import List, Optional

__version__ = "0.3.1"

AMBIGUOUS_WORDS = {
    "appropriate", "adequate", "sufficient", "reasonable", "acceptable",
    "user-friendly", "flexible", "efficient", "robust", "seamless",
    "state-of-the-art", "easy", "fast", "quickly", "significant",
    "various", "clearly", "normal", "typical", "minimal", "maximal",
    "as needed", "as required", "if possible", "if practical",
    "and/or", "etc", "tbd", "to be determined",
}

WEAK_MODALS = {"should", "may", "might", "could", "can"}
STRONG_MODAL = "shall"

VAGUE_PRONOUNS = {"it", "this", "that", "these", "those"}

UNIT_HINT_WORDS = {"fast", "quickly", "slow", "large", "small", "long", "short"}
UNIT_PATTERN = re.compile(r"\d+(\.\d+)?\s*(ms|s|sec|seconds?|minutes?|mb|gb|kb|%|hz|km|m\b)", re.I)

DEFAULT_MAX_PRECONDITIONS = 3

SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}


@dataclass
class Finding:
    rule: str
    severity: str
    message: str
    # The exact words from the requirement this finding is about, when the
    # rule can point at one.
    span: str = ""


@dataclass
class LineReport:
    line_number: int
    text: str
    findings: list = field(default_factory=list)
    # The EARS form the line conforms to ("ubiquitous", "event-driven",
    # "state-driven", "unwanted-behavior", "optional-feature", "complex"),
    # or None when it does not conform.
    ears_form: Optional[str] = None
    # Position in the file counting blank lines. line_number skips blank
    # lines; file_line does not, so CI annotations land on the right line.
    file_line: int = 0


def check_ambiguous_words(text: str) -> list:
    lowered = text.lower()
    # Sorted so findings come out in the same order on every run (a set's
    # iteration order changes between processes).
    hits = [w for w in sorted(AMBIGUOUS_WORDS) if re.search(rf"\b{re.escape(w)}\b", lowered)]
    return [
        Finding("ambiguous-word", "medium",
                f'Ambiguous term "{w}" — replace with a measurable criterion.', span=w)
        for w in hits
    ]


def check_modal_strength(text: str) -> list:
    lowered = text.lower()
    findings = []
    for w in sorted(WEAK_MODALS):
        if re.search(rf"\b{re.escape(w)}\b", lowered):
            findings.append(Finding(
                "weak-modal", "high",
                f'Uses "{w}" — a binding requirement should use "{STRONG_MODAL}" for testability.',
                span=w,
            ))
    return findings


def check_missing_units(text: str) -> list:
    lowered = text.lower()
    hits = [w for w in sorted(UNIT_HINT_WORDS) if re.search(rf"\b{re.escape(w)}\b", lowered)]
    if hits and not UNIT_PATTERN.search(text):
        return [Finding(
            "missing-unit", "high",
            f'Uses relative term(s) {hits} with no measurable unit or threshold nearby.',
            span=hits[0],
        )]
    return []


def check_vague_pronoun_lead(text: str) -> list:
    first_word = re.match(r"\s*([A-Za-z']+)", text)
    if first_word and first_word.group(1).lower() in VAGUE_PRONOUNS:
        return [Finding(
            "vague-pronoun", "low",
            f'Starts with vague pronoun "{first_word.group(1)}" — name the actual subject.',
            span=first_word.group(1),
        )]
    return []


# --- EARS structure ----------------------------------------------------------
#
# The EARS forms, in our own words:
#
#   ubiquitous          <system> shall <response>
#   event-driven        When <trigger>, <system> shall <response>
#   state-driven        While <state>, <system> shall <response>
#   unwanted-behavior   If <condition>, then <system> shall <response>
#   optional-feature    Where <feature>, <system> shall <response>
#   complex             a combination of the above, one condition after another
#
# The parser below splits a line around its first "shall": everything before
# is the condition clauses and the subject, everything after is the response.

_SHALL_RE = re.compile(r"\bshall\b", re.I)
# A condition keyword counts only at the start of the line or right after a
# comma, which is where EARS puts it.
_TRIGGER_RE = re.compile(r"(?:^\s*|,\s*)(when|while|where|if)\b", re.I)
# Lead-in words that open a clause the way EARS keywords do but are not EARS.
_LEAD_IN_RE = re.compile(
    r"^\s*(upon|after|before|during|once|whenever|unless|on|in\s+the\s+event|in\s+case|as\s+soon\s+as)\b",
    re.I,
)
# A condition keyword that appears after "shall" is a trailing condition.
# "when possible" and friends are left to the ambiguous-word rule.
_TRAILING_TRIGGER_RE = re.compile(
    r"\b(when|while|if)\b(?!\s+(?:possible|practical|required|needed|applicable))", re.I
)
# End of a sentence: ". " (or ! ?) followed by a capital letter or markup, or an
# reStructuredText note marker (" .. note::"). Abbreviations such as "e.g. x"
# are not split because the next word is lower case.
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`*:\[(])|\s\.\.\s")
_WEAK_MODAL_RE = re.compile(rf"\b({'|'.join(re.escape(w) for w in sorted(WEAK_MODALS))})\b", re.I)

_FORM_BY_KEYWORD = {
    "when": "event-driven",
    "while": "state-driven",
    "where": "optional-feature",
    "if": "unwanted-behavior",
}


@dataclass
class EarsParts:
    """What match_ears() found in one requirement line."""
    form: Optional[str] = None      # conforming EARS form, or None
    system: Optional[str] = None    # text between the conditions and "shall"; None if it cannot be told
    triggers: List[str] = field(default_factory=list)  # condition keywords, lower-cased, in order
    response: str = ""              # text after the first "shall"
    shall_count: int = 0
    lead_in: str = ""               # non-EARS lead-in word, if the line opens with one
    trailing_trigger: str = ""      # condition keyword found after "shall", if any


def match_ears(text: str) -> EarsParts:
    """Split a requirement line into EARS parts and report the form it conforms to."""
    shalls = list(_SHALL_RE.finditer(text))
    if not shalls:
        triggers = [m.group(1).lower() for m in _TRIGGER_RE.finditer(text)]
        return EarsParts(triggers=triggers)

    first = shalls[0]
    prefix, after = text[:first.start()], text[first.end():]
    trigger_matches = list(_TRIGGER_RE.finditer(prefix))
    triggers = [m.group(1).lower() for m in trigger_matches]

    system: Optional[str]
    if triggers:
        last_comma = prefix.rfind(",")
        if last_comma >= trigger_matches[0].end():
            candidate = prefix[last_comma + 1:].strip()
            candidate = re.sub(r"^then\b\s*", "", candidate, flags=re.I).strip()
            # "When A, if B the system..." leaves a condition in the candidate,
            # so the subject cannot be separated reliably.
            system = None if re.match(r"(when|while|where|if)\b", candidate, re.I) else candidate
        else:
            system = None  # no comma between the condition and the subject
    else:
        system = prefix.strip()

    lead_in = ""
    if not triggers:
        m = _LEAD_IN_RE.match(prefix)
        if m:
            lead_in = re.sub(r"\s+", " ", m.group(1))

    trailing = ""
    # Only the sentence that holds the first "shall" can carry a trailing
    # condition. A later sentence's own "If ..." / "When ..." opens a new
    # statement and is not a condition on this one.
    t = _TRAILING_TRIGGER_RE.search(_SENTENCE_END_RE.split(after, 1)[0])
    if t:
        trailing = t.group(1).lower()

    parts = EarsParts(
        system=system,
        triggers=triggers,
        response=after.strip(),
        shall_count=len(shalls),
        lead_in=lead_in,
        trailing_trigger=trailing,
    )

    conforming = system != "" and not lead_in and not trailing and bool(re.search(r"\w", after))
    if conforming:
        if not triggers:
            parts.form = "ubiquitous"
        elif len(triggers) == 1:
            parts.form = _FORM_BY_KEYWORD[triggers[0]]
        else:
            parts.form = "complex"
    return parts


def check_ears(text: str, max_preconditions: int = DEFAULT_MAX_PRECONDITIONS) -> list:
    """EARS structure findings for one line. Rule ids start with "ears-"."""
    p = match_ears(text)
    findings = []

    if p.shall_count == 0:
        # A condition with no "shall" response. A weak modal is already reported
        # by weak-modal, so do not report the same problem twice.
        if p.triggers and not _WEAK_MODAL_RE.search(text):
            findings.append(Finding(
                "ears-no-response", "high",
                f'Opens with a "{p.triggers[0]}" condition but has no "shall" response clause.',
                span=p.triggers[0],
            ))
        return findings

    if p.system == "":
        findings.append(Finding(
            "ears-missing-system", "high",
            'No subject before "shall" — name the system or component that is responsible.',
            span="shall",
        ))

    if not re.search(r"\w", p.response):
        findings.append(Finding(
            "ears-no-response", "high",
            'Nothing follows "shall" — state what the system does.',
            span="shall",
        ))

    if p.lead_in:
        findings.append(Finding(
            "ears-no-template", "medium",
            f'Opens with "{p.lead_in}", which is not an EARS keyword — start with When (event), '
            'While (state), If (unwanted behaviour) or Where (optional feature).',
            span=p.lead_in,
        ))

    if p.trailing_trigger:
        findings.append(Finding(
            "ears-no-template", "medium",
            f'Condition "{p.trailing_trigger}" comes after "shall" — move it to the front as a '
            'When/While/If/Where clause.',
            span=p.trailing_trigger,
        ))

    if p.shall_count > 1:
        findings.append(Finding(
            "ears-multiple-shall", "high",
            f'Contains {p.shall_count} "shall" clauses — write one requirement per line.',
            span="shall",
        ))

    if len(p.triggers) > max_preconditions:
        findings.append(Finding(
            "ears-too-many-preconditions", "medium",
            f'{len(p.triggers)} conditions before "shall" (limit {max_preconditions}) — '
            'consider a table or splitting the requirement.',
            span=p.triggers[0],
        ))

    return findings


RULES = [check_ambiguous_words, check_modal_strength, check_missing_units, check_vague_pronoun_lead]


def lint_line(line_number: int, text: str,
              max_preconditions: int = DEFAULT_MAX_PRECONDITIONS) -> LineReport:
    report = LineReport(line_number=line_number, text=text)
    for rule in RULES:
        report.findings.extend(rule(text))
    report.findings.extend(check_ears(text, max_preconditions))
    report.ears_form = match_ears(text).form
    return report


def lint_file(path: str, max_preconditions: int = DEFAULT_MAX_PRECONDITIONS) -> list:
    reports = []
    number = 0
    with open(path, encoding="utf-8") as f:
        for file_line, raw in enumerate(f, start=1):
            line = raw.rstrip("\n")
            if not line.strip():
                continue
            number += 1
            report = lint_line(number, line, max_preconditions)
            report.file_line = file_line
            reports.append(report)
    return reports


# --- rule selection ----------------------------------------------------------

def _rule_matches(rule: str, token: str) -> bool:
    """True if a rule id equals the token or sits under it ("ears-" or "ears" matches "ears-no-template")."""
    token = token.strip().lower()
    if not token:
        return False
    return rule == token or rule.startswith(token.rstrip("-") + "-")


def filter_findings(reports: list, select: Optional[List[str]] = None,
                    ignore: Optional[List[str]] = None) -> None:
    """Drop findings in place: keep only selected rules (if any), then remove ignored ones."""
    for r in reports:
        kept = r.findings
        if select:
            kept = [f for f in kept if any(_rule_matches(f.rule, t) for t in select)]
        if ignore:
            kept = [f for f in kept if not any(_rule_matches(f.rule, t) for t in ignore)]
        r.findings = kept


# --- output ------------------------------------------------------------------

_GITHUB_LEVEL = {"high": "error", "medium": "warning", "low": "notice"}


def _gh_escape(value: str, prop: bool = False) -> str:
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if prop:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


def format_github(reports: list, path: str) -> str:
    """GitHub Actions workflow commands, one per finding."""
    lines = []
    for r in reports:
        for f in r.findings:
            lines.append(
                f"::{_GITHUB_LEVEL.get(f.severity, 'warning')} "
                f"file={_gh_escape(path, True)},line={r.file_line or r.line_number},"
                f"title={_gh_escape(f.rule, True)}::{_gh_escape(f.message)}"
            )
    return "\n".join(lines)


def _split(value: Optional[str]) -> List[str]:
    return [t.strip() for t in value.split(",") if t.strip()] if value else []


def main():
    parser = argparse.ArgumentParser(
        description="Lint a requirements text file for ambiguous/weak language and EARS structure.")
    parser.add_argument("file", help="Path to a text file, one requirement per line")
    parser.add_argument("--json", action="store_true", help="Emit JSON (same as --format json)")
    parser.add_argument("--format", choices=["text", "json", "github"], default="text",
                        help="Output format. github emits GitHub Actions annotations.")
    parser.add_argument("--fail-on", choices=["low", "medium", "high"], default=None,
                        help="Exit with status 1 if any finding at or above this severity is present")
    parser.add_argument("--select", default=None, metavar="RULES",
                        help='Comma-separated rule ids or prefixes to keep, e.g. "weak-modal,ears-"')
    parser.add_argument("--ignore", default=None, metavar="RULES",
                        help='Comma-separated rule ids or prefixes to drop, e.g. "ears-" for 0.1.x behaviour')
    parser.add_argument("--profile", choices=["ears"], default=None,
                        help="ears: only the EARS structure rules (same as --select ears-)")
    parser.add_argument("--max-preconditions", type=int, default=DEFAULT_MAX_PRECONDITIONS, metavar="N",
                        help=f"Conditions allowed before 'shall' (default {DEFAULT_MAX_PRECONDITIONS})")
    parser.add_argument("--version", action="version", version=f"reqlint {__version__}")
    args = parser.parse_args()

    if args.profile and args.select:
        parser.error("use either --profile or --select, not both")
    if args.max_preconditions < 1:
        parser.error("--max-preconditions must be at least 1")

    select = ["ears-"] if args.profile == "ears" else _split(args.select)
    fmt = "json" if args.json else args.format

    reports = lint_file(args.file, args.max_preconditions)
    filter_findings(reports, select, _split(args.ignore))

    if fmt == "json":
        print(json.dumps([
            {"line_number": r.line_number, "text": r.text, "ears_form": r.ears_form,
             "findings": [asdict(f) for f in r.findings]}
            for r in reports
        ], indent=2))
    elif fmt == "github":
        out = format_github(reports, args.file)
        if out:
            print(out)
    else:
        flagged = [r for r in reports if r.findings]
        if not flagged:
            print(f"reqlint: {len(reports)} requirement(s) checked, no issues found.")
        for r in flagged:
            print(f"\nL{r.line_number}: {r.text}")
            for f in r.findings:
                print(f"  [{f.severity:6}] {f.rule}: {f.message}")
        print(f"\n{len(flagged)}/{len(reports)} requirement(s) flagged.")

    worst = max((SEVERITY_RANK[f.severity] for r in reports for f in r.findings), default=-1)
    if args.fail_on and worst >= SEVERITY_RANK[args.fail_on]:
        sys.exit(1)


if __name__ == "__main__":
    main()
