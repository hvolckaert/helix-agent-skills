"""Inspect a proposed new Markdown file in a private POSIX directory without opening it."""

import argparse
import os
import stat
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]


def check_destination(candidate: Path, watched_roots: list[Path] | None) -> Path:
    """The caller supplies the complete, trusted watched-root inventory on this host."""
    if os.name != "posix":
        raise ValueError("This check requires a POSIX host and permission model.")
    if not candidate.is_absolute() or ".." in candidate.parts or candidate.suffix.lower() != ".md":
        raise ValueError("Choose an absolute Markdown path without parent traversal.")
    if watched_roots is None:
        raise ValueError("Supply the configured watched roots. Unknown coverage prevents file handoff.")

    protected = [REPOSITORY]
    for root in watched_roots:
        if not root.is_absolute() or not root.is_dir():
            raise ValueError("Each watched root must be an existing absolute directory.")
        protected.append(root.resolve(strict=True))

    parent = candidate.parent.resolve(strict=True)
    if parent != candidate.parent or not parent.is_dir():
        raise ValueError("The destination parent must be an existing directory without symlink aliases.")
    if any(candidate.is_relative_to(root) for root in protected):
        raise ValueError("The destination is in a protected directory.")
    permissions = parent.stat()
    if permissions.st_uid != os.geteuid() or permissions.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ValueError("Choose a private directory owned by the current user.")
    try:
        candidate.lstat()
    except FileNotFoundError:
        return candidate
    raise ValueError("The destination is already occupied.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    inventory = parser.add_mutually_exclusive_group(required=True)
    inventory.add_argument("--watched-root", type=Path, action="append",
                           help="Repeat for every configured Knowledge watched directory.")
    inventory.add_argument("--no-watched-roots", action="store_true",
                           help="Use only when a trusted inventory confirms that no roots are watched.")
    args = parser.parse_args()
    try:
        check_destination(args.candidate, [] if args.no_watched_roots else args.watched_root)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Destination check failed: {exc}\n")
    print("Destination passed the local path and mode checks. No file was written.")


if __name__ == "__main__":
    main()
