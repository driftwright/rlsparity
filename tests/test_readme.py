import json
import re
from pathlib import Path

import yaml

README = Path(__file__).resolve().parent.parent / "README.md"
EXAMPLE_README = Path(__file__).resolve().parent.parent / "examples" / "notes" / "README.md"
DRF_EXAMPLE_README = Path(__file__).resolve().parent.parent / "examples" / "drf" / "README.md"
REUSABLE_WORKFLOW = (
    Path(__file__).resolve().parent.parent / ".github" / "workflows" / "rlsparity.yml"
)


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


def test_reusable_workflow_runs_pytest_and_uploads_the_report():
    # YAML 1.1 parses the workflow's `on:` key as boolean True.
    workflow = yaml.safe_load(REUSABLE_WORKFLOW.read_text(encoding="utf-8"))
    assert "workflow_call" in workflow[True]

    job = workflow["jobs"]["parity"]
    assert job["runs-on"] == "ubuntu-latest"
    assert "postgres" in job["services"]

    steps = job["steps"]
    pytest_runs = [
        step["run"] for step in steps if "run" in step and "--rlsparity-report=" in step["run"]
    ]
    assert len(pytest_runs) == 1

    uploads = [
        step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(uploads) == 1
    upload = uploads[0]
    assert upload["if"] == "always()"
    assert upload["with"]["if-no-files-found"] == "warn"

    report_path = upload["with"]["path"]
    assert f'--rlsparity-report="$GITHUB_WORKSPACE/{report_path}"' in pytest_runs[0]


def test_readme_report_example_is_a_version_one_report():
    examples = [block for block in blocks("json") if '"version"' in block]
    assert len(examples) == 1
    report = json.loads(examples[0])

    assert report["version"] == 1
    assert set(report) == {"version", "summary", "cases", "mismatches", "missing_grants"}
    assert {case["model"] for case in report["cases"]} == {"api.Note"}


def test_readme_gap_samples_come_from_the_public_examples():
    text = README.read_text(encoding="utf-8")

    drf_section = text.split("#### What you see", 1)[1].split("\n#### ", 1)[0]
    assert "api.Note" in drf_section
    assert "contenttypes.Note" not in drf_section
    assert "leaked ids [4] from model api.Note to alice under RLS" in drf_section

    assert "tests/demo" not in text
    assert "contenttypes.Note" not in text
    assert "leaked ids [9] from model notes.Note to bob under RLS" in text
    assert "policy rejects the update of api.Note.24 for alice under RLS" in text
    assert "policy rejects the insert for bob under RLS" in text


def test_readme_list_stricter_sample_comes_from_the_drf_example():
    text = README.read_text(encoding="utf-8")
    section = text.split("### List endpoints", 1)[1].split("\n### ", 1)[0]

    assert "omitted ids [7] to alice under RLS" in section
    assert "those ids may be on a later page; pass next_url to check them" in section
    assert "api.Note" in section
    assert "/notes/partial/" not in section


def test_readme_quickstart_shows_the_real_notes_example_summary():
    text = README.read_text(encoding="utf-8")

    assert "12 cases checked: 4 gap, 0 stricter, 8 ok, 0 errored" in text

    fences = re.findall(r"```[^\n]*\n(.*?)```", text, re.DOTALL)
    gap_row = "GAP     detail  GET     /notes/1/leaky/    bob        allowed (200)  hidden"
    ok_row = "OK      detail  GET     /notes/3/correct/  bob        denied (404)   hidden"
    assert any(gap_row in block and ok_row in block for block in fences), (
        "the Quickstart must quote the real GAP and OK rows"
    )

    assert "examples/notes/compose.yaml" in text
    assert "54321" in text


def test_design_and_agents_point_at_the_onboarding_path():
    root = README.parent
    for name in ("DESIGN.md", "AGENTS.md"):
        text = (root / name).read_text(encoding="utf-8")
        assert "(README.md#start-with-your-own-project)" in text, name

    agents = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert "pytest --rlsparity-unused=myproject.urls" in agents


def test_readme_starts_with_your_own_project_path():
    text = README.read_text(encoding="utf-8")

    assert "## Start with your own project" in text

    quickstart = text.split("## Quickstart in 5 minutes", 1)[1].split("\n## ", 1)[0]
    assert "[Start with your own project](#start-with-your-own-project)" in quickstart

    section = text.split("## Start with your own project", 1)[1].split("\n## ", 1)[0]
    assert "pip install rlsparity" in section
    assert "pip install pytest-django" in section
    assert "--rlsparity-unused=myproject.urls" in section
    assert "Unused URL-conf candidates (0):" in section
    assert "12 cases checked: 4 gap, 0 stricter, 8 ok, 0 errored" in text


def test_readmes_document_windows_powershell_setup():
    for readme in (README, EXAMPLE_README):
        text = readme.read_text(encoding="utf-8")

        assert ".venv\\Scripts\\Activate.ps1" in text
        for name in ("NAME", "USER", "PASSWORD", "HOST", "PORT"):
            assert f"$env:RLSPARITY_DB_{name} =" in text, (readme, name)
        assert "Docker Desktop" in text


def test_drf_example_readme_shows_the_real_summary_and_compose_port():
    text = DRF_EXAMPLE_README.read_text(encoding="utf-8")

    assert "10 cases checked: 4 gap, 1 stricter, 5 ok, 0 errored" in text
    assert "6 cases checked: 2 gap, 0 stricter, 4 ok, 0 errored" in text
    assert "python -m pytest -v path_cases" in text
    assert "examples/drf/compose.yaml" in text
    assert "54321" in text


def test_notes_example_readme_documents_the_unused_candidate_report():
    text = EXAMPLE_README.read_text(encoding="utf-8")

    assert "--rlsparity-unused=notes.views" in text
    assert "Unused URL-conf candidates (0):" in text
    assert "12 cases checked: 4 gap, 0 stricter, 8 ok, 0 errored" in text


def test_drf_example_readme_documents_the_unused_candidate_report():
    text = DRF_EXAMPLE_README.read_text(encoding="utf-8")

    assert "--rlsparity-unused=drfsite.urls" in text
    assert "Unused URL-conf candidates (0):" in text
    assert "10 cases checked: 4 gap, 1 stricter, 5 ok, 0 errored" in text


def test_example_existing_server_password_block_uses_the_local_port():
    text = EXAMPLE_README.read_text(encoding="utf-8")
    section = text.split("### Use an existing server", 1)[1].split("\n### ", 1)[0]
    password_blocks = [
        block
        for block in re.findall(r"```bash\n(.*?)```", section, re.DOTALL)
        if "RLSPARITY_DB_PASSWORD" in block
    ]

    assert len(password_blocks) == 1
    assert "RLSPARITY_DB_PORT=5432\n" in password_blocks[0]
    assert "54321" not in password_blocks[0]
    assert "Compose database" in section
    assert "54321" in section
