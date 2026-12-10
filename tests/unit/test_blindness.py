"""The arbiter is blind: it cannot reach raw files, and does not need them."""

import ast
from pathlib import Path

import pytest

import vericlaim.analysis
import vericlaim.decision
from tests.support import build_arbiter, decide, prepared_store
from vericlaim.schemas import EvidenceStore

FORBIDDEN_MODULES = (
    "vericlaim.agents",
    "vericlaim.ingestion",
    "vericlaim.pipeline",
    "vericlaim.retrieval",
    "pathlib",
    "os",
    "io",
    "shutil",
)
FORBIDDEN_CALLS = ("open",)


def _python_files(package) -> list[Path]:
    return sorted(Path(package.__file__).parent.rglob("*.py"))


@pytest.mark.parametrize(
    "path",
    _python_files(vericlaim.decision) + _python_files(vericlaim.analysis),
    ids=lambda p: f"{p.parent.name}/{p.name}",
)
def test_reasoning_code_imports_no_file_or_perception_code(path):
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in FORBIDDEN_CALLS, f"{path.name} calls {node.func.id}()"
            continue
        else:
            continue
        for name in names:
            assert not name.startswith(FORBIDDEN_MODULES), f"{path.name} imports {name}"


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-003"])
def test_same_decision_from_the_store_json_alone(tmp_path, monkeypatch, claim_id):
    """Serialize the store, move to an empty folder, reload it and decide again."""
    expected = decide(claim_id)
    (tmp_path / "store.json").write_text(prepared_store(claim_id).to_json())
    monkeypatch.chdir(tmp_path)
    store = EvidenceStore.from_json(Path("store.json").read_text())
    assert build_arbiter().decide(store) == expected
