"""Check Git state and enforce the committed version policy in CI."""

import argparse
import json
import runpy
import subprocess
import sys


ENGINE = ".harness/harness.py"


def git(*args):
    return subprocess.check_output(["git", "--no-pager", *args])


def committed_config(revision):
    config = json.loads(git("show", f"{revision}:harness.json"))
    if not isinstance(config, dict):
        raise ValueError("Committed harness.json must be a JSON object")
    return config


def check_version(base):
    base = git("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").decode().strip()
    established = committed_config(base)
    candidate = committed_config("HEAD")
    engine = runpy.run_path(ENGINE)
    try:
        enabled = engine["version_config"](candidate)
    except (engine["HarnessError"], TypeError):
        enabled = False
    if not enabled:
        raise ValueError("Committed candidate must have a valid, enabled version policy")
    if "version" in established and established["version"] != candidate["version"]:
        raise ValueError("Committed version policy differs from the PR base; changes require separate review")
    return subprocess.run([sys.executable, ENGINE, "version", "check", "--base", base]).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--state", action="store_true", help="reject any tracked task state")
    mode.add_argument("--base", help="check the version against the PR base commit")
    args = parser.parse_args()
    try:
        if not args.state:
            return check_version(args.base)
        if git("ls-files", "-z", "--", ".harness/state"):
            raise ValueError("Tracked paths under .harness/state are not allowed")
        return 0
    except (ValueError, subprocess.CalledProcessError) as error:
        print(f"harness-ci: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
