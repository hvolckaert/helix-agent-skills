"""Install the operational skill bundle into a client's skill directory."""

import argparse
import hashlib
from contextlib import contextmanager
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def operational_names(manifest):
    names = sorted(name for group in manifest["operational_profiles"].values() for name in group)
    declared = {row["name"] for row in manifest["skills"]}
    if (len(names) != len(declared) or set(names) != declared or
            any(not re.fullmatch(r"helix-[a-z0-9]+(?:-[a-z0-9]+)*", name) for name in names)):
        raise ValueError("Invalid operational skill selection")
    return names


def bundle_digest(directory, names):
    """Identify each installed relative path and its complete file contents."""
    digest = hashlib.sha256()
    for name in sorted(names):
        for path in sorted((directory / name).rglob("*")):
            if path.is_file():
                digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@contextmanager
def install_lock(state):
    # Both operating systems release this advisory lock when the process exits.
    with (state / "lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def checked_folders(root, names):
    present = []
    for name in names:
        folder = root / name
        if folder.is_symlink() or folder.is_junction() or (folder.exists() and not folder.is_dir()):
            raise ValueError(f"Expected a regular skill directory at {folder}")
        if folder.is_dir():
            for item in folder.rglob("*"):
                if item.is_symlink() or item.is_junction() or not (item.is_file() or item.is_dir()):
                    raise ValueError(f"Unsupported file in {folder}")
            present.append(name)
    return present


def snapshot_path(state, record, names):
    name = record["snapshot"]
    if (not re.fullmatch(r"change-[a-zA-Z0-9_-]+", name)
            or not set(record["installed"] + record["original"]).issubset(names)):
        raise ValueError("Invalid installation receipt")
    path = state / name
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise ValueError("Missing or invalid installation snapshot")
    return path


def recover(destination, state, names):
    """Undo exactly the renames that landed before an interrupted commit."""
    pending = state / "pending.json"
    if not pending.exists():
        return
    record = json.loads(pending.read_text())
    snapshot = snapshot_path(state, record, names)
    for name in record["installed"]:
        staged = snapshot / "next" / name
        if not staged.exists():
            (destination / name).rename(staged)
    for name in record["original"]:
        saved = snapshot / "previous" / name
        if saved.exists():
            saved.rename(destination / name)
    pending.unlink()
    shutil.rmtree(snapshot)


def replace_bundle(destination, state, names, source, label, previous_label, original_digest):
    installed = checked_folders(source, names)
    original = checked_folders(destination, names)
    digest = bundle_digest(source, installed)
    current = state / "current.json"
    if current.exists() and installed == original and digest == original_digest:
        # Source revisions can advance without changing the installed files.
        record = json.loads(current.read_text())
        if record["version"] != label or record["digest"] != digest or record["installed"] != installed:
            record.update(version=label, digest=digest, installed=installed)
            receipt = state / "receipt.tmp"
            receipt.write_text(json.dumps(record), encoding="utf-8")
            receipt.replace(current)
        return f"Already matches {label} (SHA-256 {digest})."

    snapshot = Path(tempfile.mkdtemp(prefix="change-", dir=state))
    staged = snapshot / "next"
    saved = snapshot / "previous"
    staged.mkdir()
    saved.mkdir()
    pending = state / "pending.json"
    try:
        for name in installed:
            shutil.copytree(source / name, staged / name)
        record = dict(snapshot=snapshot.name, installed=installed, original=original,
                      version=label, digest=digest, previous_version=previous_label,
                      previous_digest=original_digest)
        receipt = snapshot / "receipt.json"
        receipt.write_text(json.dumps(record), encoding="utf-8")
        receipt.replace(pending)
        for name in original:
            (destination / name).rename(saved / name)
        for name in installed:
            (staged / name).rename(destination / name)
        pending.replace(state / "current.json")
    except BaseException:
        if pending.exists():
            recover(destination, state, names)
        elif not (state / "current.json").exists() or (
                json.loads((state / "current.json").read_text())["snapshot"] != snapshot.name):
            shutil.rmtree(snapshot)
        raise
    return f"Installed {label} ({len(installed)} skills, SHA-256 {digest})."


def manage(action, destination, library, manifest, version):
    names = operational_names(manifest)
    dest = destination.expanduser()
    if dest.is_symlink() or dest.is_junction():
        raise ValueError("Select the real skills directory")
    dest = dest.resolve()
    if dest.is_relative_to(ROOT / "skills"):
        raise ValueError("Choose a destination outside the library source")
    state = dest.with_name(f".{dest.name}-helix-install")
    if state.is_symlink() or state.is_junction():
        raise ValueError("The installation state must be a regular directory")
    current = state / "current.json"
    if action == "status" and not state.exists():
        present = checked_folders(dest, names)
        return f"Unmanaged ({len(present)} Helix skills, SHA-256 {bundle_digest(dest, present)})."
    if action == "rollback" and not state.exists():
        raise ValueError("No previous installation to restore")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with install_lock(state):
        if action == "status" and (state / "pending.json").exists():
            raise ValueError("Interrupted installation. Run install or rollback to recover it.")
        interrupted = (state / "pending.json").exists()
        recover(dest, state, names)
        record = json.loads(current.read_text()) if current.exists() else {}
        present = checked_folders(dest, names)
        digest = bundle_digest(dest, present)
        previous = record.get("version", "pre-installation contents")
        if record and (digest != record["digest"] or present != record["installed"]):
            previous = "locally modified " + previous
        if action == "status":
            return f"{previous} ({len(present)} skills, SHA-256 {digest})."
        if action == "rollback" and interrupted:
            return f"Recovered the installation interrupted before commit ({previous})."
        if action == "rollback":
            if not record:
                raise ValueError("No previous installation to restore")
            library = snapshot_path(state, record, names) / "previous"
            original = checked_folders(library, names)
            if original != record["original"] or bundle_digest(library, original) != record["previous_digest"]:
                raise ValueError("The previous installation snapshot has changed")
            version = record["previous_version"]
        elif checked_folders(library, names) != names:
            raise ValueError("Incomplete operational skill bundle")
        dest.mkdir(mode=0o700, parents=True, exist_ok=True)
        return replace_bundle(dest, state, names, library, version, previous, digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "status", "rollback"])
    parser.add_argument("skills_dir", type=Path, help="Exact directory in which the client discovers skills")
    args = parser.parse_args()
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        # Only the committed skill files enter a bundle, even from a dirty checkout.
        archive = subprocess.check_output(["git", "archive", revision, "skills"], cwd=ROOT)
        with tempfile.TemporaryDirectory() as temp, tarfile.open(fileobj=io.BytesIO(archive)) as files:
            if any(not (f.isfile() or f.isdir()) for f in files):
                raise ValueError("The committed bundle contains links or special files")
            files.extractall(temp, filter="data")
            tree = Path(temp)
            manifest = json.loads((tree / "skills/manifest.json").read_text())
            version = f"{manifest['version']} at {revision}"
            print(manage(args.action, args.skills_dir, tree / "skills", manifest, version))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Installation: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
