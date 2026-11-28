import json
import re
from pathlib import Path

import yaml

README = Path(__file__).resolve().parent.parent / "README.md"


def blocks(language):
    text = README.read_text(encoding="utf-8")
    return re.findall(rf"```{language}\n(.*?)```", text, re.DOTALL)


def test_readme_workflow_uploads_the_report_the_pytest_step_writes():
    workflows = [block for block in blocks("yaml") if "upload-artifact" in block]
    assert len(workflows) == 1
    # YAML 1.1 parses the workflow's `on:` key as boolean True. This test never
    # reads that key.
    workflow = yaml.safe_load(workflows[0])
    job = workflow["jobs"]["parity"]

    assert "postgres" in job["services"]

    runs = [step["run"] for step in job["steps"] if "run" in step]
    pytest_runs = [run for run in runs if "--rlsparity-report=" in run]
    assert len(pytest_runs) == 1
    match = re.search(r"--rlsparity-report=(\S+)", pytest_runs[0])
    assert match is not None
    report_path = match.group(1)

    uploads = [
        step
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(uploads) == 1
    upload = uploads[0]
    assert upload["if"] == "always()"
    assert upload["with"]["if-no-files-found"] == "warn"
    assert upload["with"]["path"] == report_path


def test_readme_report_example_is_a_version_one_report():
    examples = [block for block in blocks("json") if '"version"' in block]
    assert len(examples) == 1
    report = json.loads(examples[0])

    assert report["version"] == 1
    assert set(report) == {"version", "summary", "cases", "mismatches", "missing_grants"}
