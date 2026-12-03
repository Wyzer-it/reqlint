"""Tests for the EARS structure rules, the rule-selection flags and the output formats.

As in test_reqlint.py, every rule is tested for the finding it should make and
for the finding it should not make.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import reqlint  # noqa: E402

REQLINT_PY = str(Path(__file__).resolve().parent.parent / "reqlint.py")


def ears_rules(text, **kw):
    return {f.rule for f in reqlint.lint_line(1, text, **kw).findings if f.rule.startswith("ears-")}


def run_cli(*args):
    return subprocess.run([sys.executable, REQLINT_PY, *args], capture_output=True, text=True)


# --- every conforming form is clean ----------------------------------------

@pytest.mark.parametrize("text, form", [
    ("The system shall log all faults.", "ubiquitous"),
    ("Each ECU shall report its software version.", "ubiquitous"),
    ("When the door opens, the controller shall stop the motor.", "event-driven"),
    ("While in standby, the display shall be switched off.", "state-driven"),
    ("If the bus fails, then the ECU shall enter safe mode.", "unwanted-behavior"),
    ("If the bus fails, the ECU shall enter safe mode.", "unwanted-behavior"),
    ("Where a camera is fitted, the system shall record video.", "optional-feature"),
    ("While armed, when the sensor trips, the alarm shall sound.", "complex"),
])
def test_conforming_forms_have_no_ears_findings(text, form):
    assert ears_rules(text) == set()
    assert reqlint.match_ears(text).form == form
    assert reqlint.lint_line(1, text).ears_form == form


def test_form_detection_is_case_insensitive():
    assert reqlint.match_ears("WHEN the door opens, THE CONTROLLER SHALL stop.").form == "event-driven"


def test_line_with_no_shall_and_no_condition_has_no_ears_form_and_no_ears_finding():
    assert reqlint.match_ears("The logs are kept for a year.").form is None
    assert ears_rules("The logs are kept for a year.") == set()


# --- ears-missing-system ----------------------------------------------------

@pytest.mark.parametrize("text", [
    "Shall log all faults.",
    "When the door opens, shall stop the motor.",
    "If the bus fails, then shall enter safe mode.",
])
def test_missing_system_is_flagged(text):
    assert "ears-missing-system" in ears_rules(text)
    assert reqlint.match_ears(text).form is None


def test_a_named_subject_is_not_missing():
    assert "ears-missing-system" not in ears_rules("The gateway shall reject malformed packets.")


# --- ears-no-response -------------------------------------------------------

@pytest.mark.parametrize("text", [
    "The system shall.",
    "When the door opens, the system shall",
])
def test_nothing_after_shall_is_flagged(text):
    assert "ears-no-response" in ears_rules(text)


def test_condition_without_shall_is_flagged():
    assert "ears-no-response" in ears_rules("When the door opens, close it.")


def test_condition_with_a_weak_modal_is_left_to_weak_modal():
    findings = reqlint.lint_line(1, "When the door opens, the system should close it.").findings
    rules = {f.rule for f in findings}
    assert "weak-modal" in rules
    assert "ears-no-response" not in rules


def test_a_response_after_shall_is_not_flagged():
    assert "ears-no-response" not in ears_rules("The system shall log faults.")


# --- ears-no-template -------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Upon receipt of a request, the server shall reply.",
    "After login, the system shall show the dashboard.",
    "In the event of a power loss, the unit shall save its state.",
    "Unless the user cancels, the job shall run.",
])
def test_non_ears_lead_in_is_flagged(text):
    assert "ears-no-template" in ears_rules(text)
    assert reqlint.match_ears(text).form is None


@pytest.mark.parametrize("text", [
    "The system shall respond when the user clicks save.",
    "The ECU shall reset while the watchdog is stale.",
    "The server shall retry if the first attempt fails.",
])
def test_trailing_condition_is_flagged(text):
    assert "ears-no-template" in ears_rules(text)


def test_trailing_possible_or_practical_is_left_to_the_ambiguity_rule():
    assert "ears-no-template" not in ears_rules("The system shall log transactions if possible.")


def test_a_quantifier_that_starts_with_at_is_not_a_lead_in():
    assert "ears-no-template" not in ears_rules("At least 3 users shall be supported.")


# --- ears-multiple-shall ----------------------------------------------------

def test_two_shalls_are_flagged():
    assert "ears-multiple-shall" in ears_rules("The system shall log faults and shall notify the operator.")


def test_one_shall_is_not_flagged():
    assert "ears-multiple-shall" not in ears_rules("The system shall log faults and notify the operator.")


# --- ears-too-many-preconditions --------------------------------------------

FOUR = "When A, while B, if C, where D, the system shall act."


def test_four_conditions_are_flagged_by_default():
    assert "ears-too-many-preconditions" in ears_rules(FOUR)


def test_three_conditions_are_not_flagged_by_default():
    assert "ears-too-many-preconditions" not in ears_rules("When A, while B, if C, the system shall act.")


def test_the_limit_is_configurable():
    assert "ears-too-many-preconditions" not in ears_rules(FOUR, max_preconditions=4)
    assert "ears-too-many-preconditions" in ears_rules(
        "While armed, when the sensor trips, the alarm shall sound.", max_preconditions=1)


# --- rule selection ---------------------------------------------------------

def test_select_keeps_only_matching_rules():
    reports = [reqlint.lint_line(1, "The UI should be fast.")]
    reqlint.filter_findings(reports, select=["weak-modal"])
    assert {f.rule for f in reports[0].findings} == {"weak-modal"}


def test_prefix_selects_a_whole_family():
    reports = [reqlint.lint_line(1, "Upon receipt, the server shall reply fast.")]
    reqlint.filter_findings(reports, select=["ears-"])
    assert reports[0].findings and all(f.rule.startswith("ears-") for f in reports[0].findings)


def test_prefix_without_trailing_dash_also_works():
    reports = [reqlint.lint_line(1, "Upon receipt, the server shall reply.")]
    reqlint.filter_findings(reports, ignore=["ears"])
    assert not any(f.rule.startswith("ears-") for f in reports[0].findings)


def test_ignore_removes_rules_after_select():
    reports = [reqlint.lint_line(1, "The UI should be fast.")]
    reqlint.filter_findings(reports, select=["weak-modal", "missing-unit"], ignore=["missing-unit"])
    assert {f.rule for f in reports[0].findings} == {"weak-modal"}


def test_a_rule_id_is_not_matched_by_a_longer_unrelated_prefix():
    # "ears" must not select a hypothetical rule called "earshot".
    assert not reqlint._rule_matches("earshot", "ears")


# --- CLI ----------------------------------------------------------------------

@pytest.fixture
def spec(tmp_path):
    p = tmp_path / "spec.txt"
    p.write_text(
        "The system shall log faults.\n"
        "\n"
        "Upon receipt of a request, the server shall reply.\n"
        "The response time shall be fast.\n"
    )
    return p


def test_ignoring_ears_restores_the_old_output(spec):
    out = json.loads(run_cli(str(spec), "--json", "--ignore", "ears-").stdout)
    assert not any(f["rule"].startswith("ears-") for r in out for f in r["findings"])


def test_profile_ears_shows_only_ears_findings(spec):
    out = json.loads(run_cli(str(spec), "--json", "--profile", "ears").stdout)
    rules = {f["rule"] for r in out for f in r["findings"]}
    assert rules == {"ears-no-template"}


def test_profile_and_select_together_are_rejected(spec):
    assert run_cli(str(spec), "--profile", "ears", "--select", "weak-modal").returncode == 2


def test_json_carries_the_ears_form(spec):
    out = json.loads(run_cli(str(spec), "--json").stdout)
    assert [r["ears_form"] for r in out] == ["ubiquitous", None, "ubiquitous"]


def test_max_preconditions_flag(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("While armed, when the sensor trips, the alarm shall sound.\n")
    assert "ears-too-many-preconditions" in run_cli(str(p), "--max-preconditions", "1").stdout
    assert "ears-too-many-preconditions" not in run_cli(str(p)).stdout


def test_max_preconditions_must_be_positive(spec):
    assert run_cli(str(spec), "--max-preconditions", "0").returncode == 2


def test_fail_on_uses_the_filtered_findings(spec):
    # Only the ears-no-template (medium) finding remains, so a high gate passes.
    assert run_cli(str(spec), "--profile", "ears", "--fail-on", "high").returncode == 0
    assert run_cli(str(spec), "--profile", "ears", "--fail-on", "medium").returncode == 1


# --- GitHub annotations -------------------------------------------------------

def test_github_format_uses_the_real_file_line_and_severity_level(spec):
    out = run_cli(str(spec), "--format", "github").stdout.splitlines()
    # "Upon receipt..." is file line 3 (a blank line sits at line 2).
    assert any(l.startswith("::warning ") and "line=3," in l and "title=ears-no-template" in l for l in out)
    # "The response time shall be fast." is file line 4.
    assert any(l.startswith("::error ") and "line=4," in l and "title=missing-unit" in l for l in out)


def test_github_format_prints_nothing_for_a_clean_file(tmp_path):
    p = tmp_path / "ok.txt"
    p.write_text("The system shall log faults.\n")
    assert run_cli(str(p), "--format", "github").stdout == ""


def test_github_escaping():
    assert reqlint._gh_escape("a%b\nc") == "a%25b%0Ac"
    assert reqlint._gh_escape("a:b,c", prop=True) == "a%3Ab%2Cc"


def test_line_numbers_still_skip_blank_lines_but_file_lines_do_not(spec):
    reports = reqlint.lint_file(str(spec))
    assert [r.line_number for r in reports] == [1, 2, 3]
    assert [r.file_line for r in reports] == [1, 3, 4]


# --- 0.3.1: conditions in a later sentence are not trailing conditions -------

@pytest.mark.parametrize("text", [
    "If the primary process receives a termination signal, it shall call the shutdown function. "
    "If a secondary process receives a termination signal, it shall terminate itself.",
    "The Persistency shall support atomic writes. .. note:: Either all pairs are written when the "
    "write succeeds or none.",
    "The time feature shall provide an API to read the accuracy qualifier. Note: the qualifier "
    "shall reflect the accuracy when synchronised.",
    "Software Compute Units shall handle any exceptions inside the interface functions. "
    "Software Compute Units shall signal an error if they fail.",
])
def test_a_condition_in_a_later_sentence_is_not_a_trailing_condition(text):
    assert "ears-no-template" not in ears_rules(text)
    assert reqlint.match_ears(text).trailing_trigger == ""


@pytest.mark.parametrize("text", [
    "The system shall respond when the user clicks save. The log shall be kept.",
    "The ECU shall reset while the watchdog is stale. Note: see the safety manual.",
])
def test_a_trailing_condition_in_the_first_sentence_is_still_flagged(text):
    assert "ears-no-template" in ears_rules(text)


def test_an_abbreviation_does_not_end_the_sentence():
    # "e.g." is followed by a lower-case word, so the condition stays in the sentence.
    assert "ears-no-template" in ears_rules("The unit shall log faults, e.g. when the bus fails.")


# --- 0.3.1: output order does not depend on hash randomisation --------------

def test_findings_come_out_in_the_same_order_in_every_process(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("The UI should be fast, efficient, flexible, robust and appropriate.\n")
    outputs = set()
    for seed in ("0", "1", "2", "3", "4", "5"):
        r = subprocess.run([sys.executable, REQLINT_PY, str(p), "--json"], capture_output=True,
                           text=True, env={"PYTHONHASHSEED": seed, "PATH": ""})
        assert r.returncode == 0, r.stderr
        outputs.add(r.stdout)
    assert len(outputs) == 1


def test_ambiguous_words_are_reported_alphabetically():
    findings = reqlint.lint_line(1, "The UI shall be flexible, efficient and robust.").findings
    words = [f.span for f in findings if f.rule == "ambiguous-word"]
    assert words == sorted(words) and len(words) == 3
