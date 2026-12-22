# =============================================================================
# src/lineage.py: which inputs a run read, and which text was signed (Step 9c)
# =============================================================================
# input_files maps each input file a run read to the SHA-256 of its raw
# bytes, from src/hashing.py's file_sha256, the one hash of an input file. A
# file inside the project is keyed by its path from the project's root, in
# forward slashes ("data/actuals_ytd.csv"), so the same file has the same key
# on every machine; any other file by its path as given.
#
# text_sha256 is the hash of a text, not of a file: the sign-off record keeps
# the hash of the exact text signed as signed_text_sha256.
# =============================================================================

from __future__ import annotations

import hashlib
from pathlib import Path

from src.hashing import file_sha256

ROOT = Path(__file__).resolve().parent.parent


def path_key(path) -> str:
    """An input file's key in input_files: its path from the project's root
    when it is inside the project, else its path as given."""
    try:
        return Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def input_files(paths) -> dict:
    """{path key: SHA-256 of the file's raw bytes}, in the order given."""
    return {path_key(path): file_sha256(path) for path in paths}


def text_sha256(text: str) -> str:
    """SHA-256 of a text's UTF-8 bytes: a signed text's hash, never a file's."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def short(sha: str) -> str:
    """The first 12 characters of a SHA-256, as a PDF prints it."""
    return sha[:12]


def signoff_links(*, flags, input_files_used, signed_text, note_text=None) -> dict:
    """What a sign-off record adds to link it up (Steps 9b, 9c and 11): every
    flag the reviewer saw, as acknowledged_flags; the run's input files; the
    SHA-256 of the exact text signed; and the SHA-256 of the reviewer's note
    that stands at sign-off, or None when there is no note."""
    return {"acknowledged_flags": list(flags),
            "input_files": dict(input_files_used),
            "signed_text_sha256": text_sha256(signed_text),
            "signed_note_sha256": None if note_text is None else text_sha256(note_text)}
