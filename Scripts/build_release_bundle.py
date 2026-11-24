"""Build a source bundle from the Phoenix runtime allowlist."""

from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


RUNTIME_DIRECTORIES = (
    "AI",
    "Config",
    "Core",
    "Dashboard",
    "Data",
    "Database",
    "Execution",
    "Logs",
    "MT5_Bridge",
    "Position_Manager",
)
RUNTIME_ROOT_FILES = (
    "run_dashboard.py",
    "run_phoenix_live_demo.py",
    "requirements-release.txt",
    "requirements-dashboard.txt",
    "requirements-mt5.txt",
    "README.md",
)
DOCUMENT_FILES = (
    "Docs/DATABASE_BACKUP_RECOVERY.md",
    "Docs/RELEASE_DEPLOYMENT_ROLLBACK.md",
    "Docs/TRADE_LIFECYCLE.md",
    "Docs/V1_SCOPE_AND_ACCEPTANCE.md",
    "Docs/ROADMAP_COMPLETION_PLAN.md",
    "Docs/Docs/Docs/03_ROADMAP.md",
)
EA_SOURCE_FILES = ("MT5/Experts/PhoenixAI_v3_21.mq5",)
REQUIRED_FILES = frozenset(
    {
        "AI/main.py",
        "Config/settings.py",
        "Dashboard/app.py",
        "run_dashboard.py",
        "run_phoenix_live_demo.py",
        "requirements-release.txt",
        "requirements-dashboard.txt",
        "requirements-mt5.txt",
    }
)
EXCLUDED_SUFFIXES = frozenset(
    {".bak", ".backup", ".db", ".sqlite", ".sqlite3", ".tmp", ".log", ".jsonl"}
)
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)


def _is_release_source(relative_path: Path) -> bool:
    parts = relative_path.parts
    name = relative_path.name.casefold()

    if any(part.startswith(".") or part == "__pycache__" for part in parts):
        return False
    if relative_path.suffix.casefold() in EXCLUDED_SUFFIXES:
        return False
    if name.startswith("mt5_credentials") and name != "mt5_credentials.example.py":
        return False
    return relative_path.suffix.casefold() == ".py"


def _collect_files(project_root: Path) -> dict[str, Path]:
    selected: dict[str, Path] = {}

    for directory in RUNTIME_DIRECTORIES:
        folder = project_root / directory
        if not folder.is_dir():
            continue
        for source in folder.rglob("*"):
            if not source.is_file() or source.is_symlink():
                continue
            relative = source.relative_to(project_root)
            if _is_release_source(relative):
                selected[relative.as_posix()] = source

    explicit_files = RUNTIME_ROOT_FILES + DOCUMENT_FILES + EA_SOURCE_FILES
    for relative_name in explicit_files:
        source = project_root / Path(relative_name)
        if source.is_file() and not source.is_symlink():
            selected[relative_name] = source

    example = project_root / "Config" / "mt5_credentials.example.py"
    if example.is_file() and not example.is_symlink():
        selected["Config/mt5_credentials.example.py"] = example

    return dict(sorted(selected.items()))


def build_release_bundle(project_root: Path, output_path: Path) -> dict:
    """Create a deterministic source ZIP, excluding local state and secrets."""
    project_root = Path(project_root).resolve()
    output_path = Path(output_path).resolve()
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite bundle: {output_path}")

    files = _collect_files(project_root)
    missing = sorted(REQUIRED_FILES - files.keys())
    if missing:
        raise FileNotFoundError(
            "Release source is incomplete; missing: " + ", ".join(missing)
        )

    settings = (project_root / "Config" / "settings.py").read_text(
        encoding="utf-8"
    )
    version_match = re.search(
        r"^VERSION\s*=\s*['\"]([^'\"]+)['\"]", settings, re.MULTILINE
    )
    if version_match is None:
        raise ValueError("Config/settings.py has no literal VERSION")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    digest_rows = []
    with ZipFile(output_path, "w", compression=ZIP_DEFLATED, compresslevel=9) as bundle:
        for archive_name, source in files.items():
            content = source.read_bytes()
            digest_rows.append(
                f"{hashlib.sha256(content).hexdigest()}  {archive_name}"
            )
            info = ZipInfo(archive_name, date_time=ZIP_TIMESTAMP)
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)

        manifest = ("\n".join(digest_rows) + "\n").encode("utf-8")
        info = ZipInfo("MANIFEST.sha256", date_time=ZIP_TIMESTAMP)
        info.compress_type = ZIP_DEFLATED
        info.external_attr = 0o100644 << 16
        bundle.writestr(info, manifest, compress_type=ZIP_DEFLATED, compresslevel=9)

    return {
        "path": output_path,
        "version": version_match.group(1),
        "file_count": len(files),
        "archive_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("dist") / "phoenix-ai-source.zip",
        help="Output ZIP path (must not already exist).",
    )
    options = parser.parse_args(argv)
    project_root = Path(__file__).resolve().parents[1]
    result = build_release_bundle(project_root, options.output)
    print(
        f"Bundle Phoenix {result['version']}: {result['file_count']} files; "
        f"SHA-256 {result['archive_sha256']}\n{result['path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
