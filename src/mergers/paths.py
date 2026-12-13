"""Folders of the repository, used by every step."""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"  # downloaded and hand-placed inputs, see DATA.md
DERIVED = ROOT / "data" / "derived"  # everything the steps write


def require(folder: pathlib.Path, pattern: str) -> list[pathlib.Path]:
    """The files in folder that match pattern; stop before anything is written if there are none.

    Inputs placed by hand (DATA.md) may be missing on a fresh checkout. The step then ends with an
    error, and the Makefile keeps the result from the repository.
    """
    files = sorted(folder.glob(pattern))
    if not files:
        raise SystemExit(f"no {pattern} in {folder.relative_to(ROOT)}, see DATA.md")
    return files
