"""Contract tests for the executed FinIntel ML v3 academic pipeline notebook.

Pins structure, Google Colab AI Ultra runtime metadata/hooks, clean Ruff-checked code,
top-to-bottom execution integrity, >= 13 high-resolution embedded figures, and exact
bit-for-bit parity with live production snapshot artifact_sha256.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import nbformat

REPO_ROOT = Path(__file__).resolve().parents[2]
NOTEBOOKS_DIR = REPO_ROOT / "notebooks"
NOTEBOOK_PATH = (
    NOTEBOOKS_DIR / "FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb"
)
EXPECTED_ARTIFACT_SHA256 = (
    "5d15e497be7857954f815a87e6f7140f89c8dccd0468eefa6293e9ef216ff53c"
)
PNG_MAGIC_HEADER = b"\x89PNG\r\n\x1a\n"
MIN_EMBEDDED_PNG_COUNT = 13
MIN_EMBEDDED_PNG_BYTES = 10_000


def _load_notebook_dict() -> dict[str, Any]:
    assert NOTEBOOK_PATH.is_file(), f"Notebook does not exist: {NOTEBOOK_PATH}"
    raw_text = NOTEBOOK_PATH.read_text(encoding="utf-8")
    parsed = json.loads(raw_text)
    assert isinstance(parsed, dict), "Notebook JSON root must be an object."
    return cast(dict[str, Any], parsed)


def _cell_source_text(cell: dict[str, Any]) -> str:
    source = cell.get("source", "")
    if isinstance(source, list):
        return "".join(str(line) for line in source)
    return str(source)


def _extract_output_text(cell: dict[str, Any]) -> str:
    chunks: list[str] = []
    outputs = cell.get("outputs", [])
    if not isinstance(outputs, list):
        return ""
    for out in outputs:
        if not isinstance(out, dict):
            continue
        out_type = out.get("output_type")
        if out_type == "stream":
            text = out.get("text", "")
            chunks.append(
                "".join(str(x) for x in text) if isinstance(text, list) else str(text)
            )
        elif out_type in {"execute_result", "display_data"}:
            data = out.get("data", {})
            if isinstance(data, dict):
                plain = data.get("text/plain", "")
                if plain:
                    chunks.append(
                        "".join(str(x) for x in plain)
                        if isinstance(plain, list)
                        else str(plain)
                    )
                html = data.get("text/html", "")
                if html:
                    chunks.append(
                        "".join(str(x) for x in html)
                        if isinstance(html, list)
                        else str(html)
                    )
    return "\n".join(chunks)


def _resolve_ruff_executable() -> str:
    venv_ruff = Path(sys.executable).parent / (
        "ruff.exe" if sys.platform == "win32" else "ruff"
    )
    if venv_ruff.is_file():
        return str(venv_ruff)
    found = shutil.which("ruff")
    assert found is not None, "ruff executable not found in venv or PATH."
    return found


def test_academic_notebook_exists_and_has_valid_nbformat() -> None:
    """Notebook exists as sole deliverable in notebooks/, passes nbformat v4 & Colab Ultra metadata."""
    assert NOTEBOOKS_DIR.is_dir(), f"Missing notebooks directory: {NOTEBOOKS_DIR}"
    ipynb_files = sorted(p.name for p in NOTEBOOKS_DIR.glob("*.ipynb"))
    assert ipynb_files == [NOTEBOOK_PATH.name], (
        f"Expected sole notebook {NOTEBOOK_PATH.name} in notebooks/, found {ipynb_files}"
    )
    stray_py = sorted(p.name for p in NOTEBOOKS_DIR.glob("*.py"))
    assert stray_py == [], f"Unexpected temporary .py files in notebooks/: {stray_py}"

    nb_dict = _load_notebook_dict()
    assert nb_dict.get("nbformat") == 4, (
        f"Expected nbformat=4, got {nb_dict.get('nbformat')}"
    )
    assert int(nb_dict.get("nbformat_minor", -1)) >= 0

    validate_fn: Any = nbformat.validate
    validate_fn(nb_dict)

    metadata = nb_dict.get("metadata", {})
    assert isinstance(metadata, dict)
    colab_meta = metadata.get("colab", {})
    assert isinstance(colab_meta, dict), "Missing top-level metadata.colab block."
    assert colab_meta.get("gpuType") == "A100", (
        f"Colab Ultra metadata must pin gpuType='A100', got {colab_meta.get('gpuType')!r}"
    )
    assert colab_meta.get("machine_shape") == "hm", (
        "Colab Ultra metadata must pin machine_shape='hm' (High-RAM)."
    )
    assert colab_meta.get("toc_visible") is True, (
        "Colab Ultra metadata must enable toc_visible=True."
    )
    assert metadata.get("accelerator") == "GPU"
    assert metadata.get("gpuClass") == "premium"


def test_academic_notebook_structure_colab_hook_and_clean_code(tmp_path: Path) -> None:
    """Notebook has 10 academic sections, Colab Ultra Cell 1 hook, clean imports, and 0 Ruff errors."""
    nb_dict = _load_notebook_dict()
    cells = nb_dict.get("cells", [])
    assert isinstance(cells, list) and len(cells) >= 20

    markdown_sources = [
        _cell_source_text(c) for c in cells if c.get("cell_type") == "markdown"
    ]
    code_cells = [c for c in cells if c.get("cell_type") == "code"]
    assert len(code_cells) >= 10, "Expected at least 10 code cells."

    full_markdown = "\n\n".join(markdown_sources)
    for section_num in range(1, 11):
        pattern = rf"(?m)^##\s+(?:Phần\s+|Section\s+)?{section_num}\b"
        assert re.search(pattern, full_markdown) is not None, (
            f"Missing Level-2 Markdown heading for Section {section_num}."
        )
    assert "STATISTICAL_TIE" in full_markdown, (
        "Notebook Markdown must transparently document the STATISTICAL_TIE limitation."
    )

    first_code_src = _cell_source_text(code_cells[0])
    assert "google.colab" in first_code_src, (
        "First code cell must auto-detect Google Colab ('google.colab' in sys.modules)."
    )
    assert "IN_COLAB" in first_code_src
    assert "POLARS_MAX_THREADS" in first_code_src
    assert "FININTEL_DUCKDB_MEMORY_LIMIT" in first_code_src
    bootstrap_pos = first_code_src.find("_bootstrap_colab_ultra()")
    xgb_import_pos = first_code_src.find("import xgboost")
    assert (
        bootstrap_pos != -1 and xgb_import_pos != -1 and bootstrap_pos < xgb_import_pos
    ), (
        "Colab bootstrap must execute before importing ML libraries (xgboost/seaborn/polars)."
    )

    matplotlib_import_cells = [
        idx
        for idx, cell in enumerate(code_cells)
        if re.search(r"(?m)^\s*(?:import|from)\s+matplotlib\b", _cell_source_text(cell))
    ]
    assert len(matplotlib_import_cells) == 1, (
        f"Expected exactly 1 code cell importing matplotlib, found cells {matplotlib_import_cells}"
    )

    all_code_joined = "\n\n".join(_cell_source_text(c) for c in code_cells)
    assert "cuda" in all_code_joined, (
        "Expected real CUDA/CPU hardware accelerator benchmark support in notebook code."
    )

    forbidden_patterns: tuple[tuple[str, str], ...] = (
        (r"\bunittest\.mock\b", "unittest.mock usage is forbidden"),
        (r"\bMagicMock\b|\bmonkeypatch\b", "mocking utilities are forbidden"),
        (r"#\s*type:\s*ignore", "# type: ignore suppression is forbidden"),
        (r"#\s*noqa\b", "# noqa suppression is forbidden"),
    )
    for pattern, reason in forbidden_patterns:
        assert re.search(pattern, all_code_joined) is None, (
            f"Notebook code violates hygiene rule: {reason}"
        )

    extracted_script = tmp_path / "extracted_notebook_cells.py"
    parts: list[str] = []
    for idx, cell in enumerate(code_cells, start=1):
        parts.append(f"# %% [code cell {idx}]\n{_cell_source_text(cell).rstrip()}\n")
    extracted_script.write_text("\n".join(parts), encoding="utf-8")

    ruff_exe = _resolve_ruff_executable()
    proc = subprocess.run(
        [ruff_exe, "check", "--no-fix", str(extracted_script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Ruff check failed on extracted notebook Python cells:\n{proc.stdout}\n{proc.stderr}"
    )


def test_academic_notebook_executed_outputs_figures_and_production_parity() -> None:
    """Executed notebook has sequential counts, 0 errors, >=13 PNGs (>10KB), and production parity."""
    nb_dict = _load_notebook_dict()
    cells = nb_dict.get("cells", [])
    code_cells = [c for c in cells if c.get("cell_type") == "code"]
    assert code_cells, "Notebook has no code cells."

    exec_counts = [c.get("execution_count") for c in code_cells]
    expected_counts = list(range(1, len(code_cells) + 1))
    assert exec_counts == expected_counts, (
        f"Code cells must have sequential execution_count 1..{len(code_cells)}, got {exec_counts}"
    )

    png_sizes: list[int] = []
    all_output_texts: list[str] = []

    for idx, cell in enumerate(code_cells, start=1):
        outputs = cell.get("outputs", [])
        assert isinstance(outputs, list)
        for out in outputs:
            assert isinstance(out, dict)
            assert out.get("output_type") != "error", (
                f"Code cell {idx} raised an execution error: "
                f"{out.get('ename')}: {out.get('evalue')}"
            )
            if out.get("output_type") == "stream" and out.get("name") == "stderr":
                raw_err = out.get("text", "")
                stderr_txt = (
                    "".join(str(x) for x in raw_err)
                    if isinstance(raw_err, list)
                    else str(raw_err)
                )
                assert "UserWarning" not in stderr_txt, (
                    f"Code cell {idx} emitted an unhandled UserWarning to stderr:\n{stderr_txt}"
                )
                assert "TqdmWarning" not in stderr_txt, (
                    f"Code cell {idx} emitted a TqdmWarning to stderr:\n{stderr_txt}"
                )
                assert "findfont:" not in stderr_txt, (
                    f"Code cell {idx} emitted a matplotlib findfont warning to stderr:\n{stderr_txt}"
                )
            if out.get("output_type") in {"display_data", "execute_result"}:
                data = out.get("data", {})
                if isinstance(data, dict) and "image/png" in data:
                    raw_b64 = data["image/png"]
                    b64_str = (
                        "".join(str(chunk) for chunk in raw_b64)
                        if isinstance(raw_b64, list)
                        else str(raw_b64)
                    )
                    decoded = base64.b64decode(b64_str)
                    assert decoded.startswith(PNG_MAGIC_HEADER), (
                        f"Embedded image/png in cell {idx} is not a valid PNG."
                    )
                    assert len(decoded) > MIN_EMBEDDED_PNG_BYTES, (
                        f"Embedded PNG in cell {idx} too small ({len(decoded)} bytes <= 10 KB)."
                    )
                    png_sizes.append(len(decoded))

        cell_text = _extract_output_text(cell)
        assert "Traceback (most recent call last):" not in cell_text, (
            f"Found Python traceback in cell {idx} output."
        )
        all_output_texts.append(cell_text)

    assert len(png_sizes) >= MIN_EMBEDDED_PNG_COUNT, (
        f"Expected at least {MIN_EMBEDDED_PNG_COUNT} embedded PNG figures, found {len(png_sizes)}"
    )

    combined_output = "\n".join(all_output_texts)
    required_markers: tuple[tuple[str, str], ...] = (
        (EXPECTED_ARTIFACT_SHA256, "exact production artifact_sha256"),
        ("v2_parsimonious_multimodal", "promoted 28-feature set identifier"),
        ("prior_adjusted_recent8q", "Saerens 2002 prior-shift calibration identifier"),
        ("XGBoost", "champion model identifier"),
        ("0.3201", "production pooled OOS PR-AUC (0.3201)"),
        ("0.8154", "production pooled OOS ROC-AUC (0.8154)"),
        ("0.0136", "production uniform ECE (0.01365)"),
        ("TreeSHAP additivity", "TreeSHAP float32 additivity check"),
        ("English SHAP label leaks: 0", "zero English SHAP label leak assertion"),
    )
    for marker, description in required_markers:
        assert marker in combined_output, (
            f"Executed notebook output missing {description} ({marker!r})."
        )
    assert (
        "GPU CUDA (Colab AI Ultra A100)" not in combined_output
        or "A100" in combined_output.replace("GPU CUDA (Colab AI Ultra A100)", "")
    ), "Hardware benchmark must not hardcode Colab A100 label on non-A100 GPU hosts."
