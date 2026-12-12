"""Same offline checks locally and in CI; never starts an MCP server."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    for args in (
        [sys.executable, "-m", "scripts.validate_skills"],
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
        ["git", "diff", "--check"],
    ):
        result = subprocess.run(args, cwd=ROOT, check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
