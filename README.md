# reqlint

[![CI](https://github.com/Wyzer-it/reqlint/actions/workflows/ci.yml/badge.svg)](https://github.com/Wyzer-it/reqlint/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/wyzer-reqlint.svg)](https://pypi.org/project/wyzer-reqlint/)
[![Python versions](https://img.shields.io/pypi/pyversions/wyzer-reqlint.svg)](https://pypi.org/project/wyzer-reqlint/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

![reqlint — catch untestable language in requirements before it reaches a supplier](https://raw.githubusercontent.com/Wyzer-it/reqlint/main/assets/reqlint-card.png)

**Catch untestable requirements before they reach a supplier.**

`reqlint` reads a requirements file and flags the language a test engineer cannot turn into a test case — ambiguous adjectives, weak modals, performance claims with no number attached.

One file. No dependencies. MIT licensed. Python 3.8+.

```bash
pip install wyzer-reqlint
reqlint your-requirements.txt
```

> The PyPI distribution is **`wyzer-reqlint`** — the name `reqlint` was already taken on PyPI by an unrelated dependency-pinning tool. The command you run is still `reqlint`.

Prefer not to install anything? It's a single file with no dependencies:

```bash
curl -O https://raw.githubusercontent.com/Wyzer-it/reqlint/main/reqlint.py
python3 reqlint.py your-requirements.txt
```

Or clone and try it on the bundled example:

```bash
git clone https://github.com/Wyzer-it/reqlint.git
cd reqlint
python3 reqlint.py examples/sample-requirements.txt
```

## What it looks like

Input — six requirements that would pass most reviews:

```text
The system shall respond to a user request within 200 ms under normal load.
The UI should be user-friendly and appropriate for all users.
It shall handle errors gracefully.
The response time shall be fast.
The system may log all transactions if practical.
The gateway shall reject malformed packets and return an HTTP 400 status code.
```

Output:

```text
L2: The UI should be user-friendly and appropriate for all users.
  [medium] ambiguous-word: Ambiguous term "user-friendly" — replace with a measurable criterion.
  [medium] ambiguous-word: Ambiguous term "appropriate" — replace with a measurable criterion.
  [high  ] weak-modal: Uses "should" — a binding requirement should use "shall" for testability.

L3: It shall handle errors gracefully.
  [low   ] vague-pronoun: Starts with vague pronoun "It" — name the actual subject.

L4: The response time shall be fast.
  [medium] ambiguous-word: Ambiguous term "fast" — replace with a measurable criterion.
  [high  ] missing-unit: Uses relative term(s) ['fast'] with no measurable unit or threshold nearby.

5/6 requirement(s) flagged.
```

One requirement per line. That's the whole input format.

## What it catches

| Rule | Severity | Example |
|------|----------|---------|
| `ambiguous-word` | medium | "appropriate", "user-friendly", "as required", "TBD" |
| `weak-modal` | high | "should", "may", "could" where a binding requirement needs "shall" |
| `missing-unit` | high | "shall be fast" with no ms/s/%/Hz anywhere in the line |
| `vague-pronoun` | low | "It shall…", "This shall…" — the subject is missing |

The ambiguity word lists are plain sets at the top of `reqlint.py`, informed by common requirements-writing practice — edit them to match your house style. They are not a copy of any standard, and `reqlint` is not endorsed by or certified against INCOSE or any other body.

### EARS structure rules

`reqlint` also checks the shape of each requirement against the EARS (Easy Approach to Requirements Syntax) templates described by Mavin et al., *Easy Approach to Requirements Syntax (EARS)*, RE'09. The forms it recognises:

| Form | Shape |
|------|-------|
| ubiquitous | `The <system> shall <response>` |
| event-driven | `When <trigger>, the <system> shall <response>` |
| state-driven | `While <state>, the <system> shall <response>` |
| unwanted behaviour | `If <condition>, then the <system> shall <response>` |
| optional feature | `Where <feature>, the <system> shall <response>` |
| complex | a combination, e.g. `While <state>, when <trigger>, the <system> shall <response>` |

| Rule | Severity | Fires when |
|------|----------|------------|
| `ears-no-template` | medium | the line opens with a non-EARS lead-in ("Upon…", "After…", "Unless…") or puts a condition after `shall` |
| `ears-missing-system` | high | nothing names the subject before `shall` |
| `ears-no-response` | high | nothing follows `shall`, or a condition has no `shall` clause at all |
| `ears-multiple-shall` | high | more than one `shall` on a line — assumes one requirement per line, so text with several sentences (or a note that repeats `shall`) is flagged |
| `ears-too-many-preconditions` | medium | more than three conditions before `shall` (change with `--max-preconditions`) |

`--json` output includes an `ears_form` field per line: the form the requirement conforms to, or `null`.

Known limits: this is pattern matching on one line, not a parser. A leading requirement ID such as `REQ-12:` is read as part of the subject, so put IDs in a separate column or strip them first. Lines with no `shall` and no condition keyword get no EARS findings; `weak-modal` covers `should` and friends.

```bash
reqlint spec.txt --profile ears            # structure checks only
reqlint spec.txt --ignore ears-            # the 0.1.x behaviour
reqlint spec.txt --select weak-modal,ears- # pick rules by id or prefix
```

## In CI

```bash
python3 reqlint.py requirements.txt --fail-on high   # exit 1 if any high-severity finding
python3 reqlint.py requirements.txt --json           # machine-readable, for dashboards
python3 reqlint.py requirements.txt --format github  # inline annotations on pull requests
```

As a GitHub Actions gate:

```yaml
- uses: actions/setup-python@v5
  with:
    python-version: '3.12'
- run: python3 reqlint.py requirements/*.txt --fail-on high
```

## Why bother

Catching ambiguous requirement language early is cheap. Catching it after the spec ships to a supplier, or after it has been built, is not — the cost of removing a defect rises the later it is found (Boehm & Basili, ["Software Defect Reduction Top 10 List"](https://doi.org/10.1109/2.962984), *IEEE Computer* 34(1), 2001, which reports the effect while noting the ratio varies widely with system size and criticality).

`reqlint` handles the cheapest tier of that problem — wording no one can test — at commit time, for free.

## What it deliberately does not do

`reqlint` is a **language** lint. It reads one line at a time and has no idea what your system does. It will not find:

- **Contradictions** — two requirements that cannot both be satisfied, especially when they share no vocabulary
- **Duplicates** — the same requirement written twice in different words, across different documents
- **Gaps** — the requirement that should exist and doesn't
- **Traceability breaks** — links pointing at requirements that moved or died

Those need to compare requirements *against each other*, across a whole document set. That is a substantially harder problem, and naive text-similarity approaches produce enough false positives to be unusable at spec scale — we wrote up why, and what actually works, here:

**→ [Contradiction detection in specs: why hybrid approaches beat pure similarity](https://wyzer.it/blog/contradiction-detection-hybrid-approaches)**

And on why manual review misses most of these even when someone is looking for them — formal requirements inspections average 78% defect removal, the weakest figure of any inspection type ever measured, and the survivors are concentrated in exactly this class:

**→ [Three kinds of contradiction, and why more reviewers find fewer of them](https://wyzer.it/blog/three-kinds-of-contradiction-manual-review)**

It is also the problem [Wyzer Detective](https://wyzer.it/detective/product) exists to solve: duplicates, contradictions and gaps across a full requirement set, with every finding traced back to its exact source reference so a reviewer can check the work. Built for teams working to AUTOSAR, ISO 26262 and ASPICE.

Expect false positives from `reqlint` itself, by design — it flags "normal load" as ambiguous even in an otherwise well-formed requirement. Tune the word lists; they are meant to be edited.

## Tests

```bash
pip install pytest
pytest
```

93 tests cover each rule's true and false positives, blank-line handling, the
`--fail-on` exit codes, rule selection, and the JSON and GitHub output. CI runs them on Python 3.8, 3.10,
3.12 and 3.13.

## Contributing

Issues and pull requests welcome — especially additions to the word lists from other domains and standards.

## License

MIT © 2026 [Wyzer.it Ltd](https://wyzer.it)
