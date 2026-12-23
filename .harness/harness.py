#!/usr/bin/env python3
"""Project-local workflow and verification for agent-assisted coding."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


VERSION = "0.1.0"
SOURCE = Path(__file__).resolve()
ENGINE = ".harness/harness.py"
CONFIG = "harness.json"
BEGIN = "<!-- agent-harness:begin -->"
END = "<!-- agent-harness:end -->"
GUIDANCE = """{begin}
# Agent workflow

- Read `docs/ARCHITECTURE.md` and the relevant `docs/adr/` entries first.
- Keep approved scope, acceptance criteria, and handoff in `tasks/<id>/`.
- Use one Git worktree per concurrent task. Run `python3 .harness/harness.py --help`.
- Verify with the project's checks. A separate reviewer checks the diff against the brief.
- Do not push or open a pull request without permission. Leave merging to a human.
{end}""".format(begin=BEGIN, end=END)

PROFILES = {
    "generic": [],
    "python": [("test", ["python3", "-m", "unittest", "discover", "-s", "tests"])],
    "elixir": [("format", ["mix", "format", "--check-formatted"]), ("test", ["mix", "test"])],
    "dotnet": [("test", ["dotnet", "test"])],
    "haskell": [("build", ["cabal", "build", "all"]), ("test", ["cabal", "test", "all"])],
}
NEXT_STATUS = {
    "planned": {"in-progress"},
    "in-progress": {"in-review"},
    "in-review": {"in-progress", "done"},
    "done": {"in-progress"},
}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class HarnessError(Exception):
    pass


def git(cwd, *args):
    out = subprocess.run(
        ["git", *args], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if out.returncode:
        raise HarnessError(os.fsdecode(out.stderr).strip() or f"git {args[0]} failed")
    return out.stdout


def repo_root():
    return Path(os.fsdecode(git(Path.cwd(), "rev-parse", "--show-toplevel").rstrip(b"\n")))


def project_path(root, relative):
    path = root
    for part in Path(relative).parts:
        path /= part
        if path.is_symlink():
            raise HarnessError(f"Refusing to use a symlink for {path}")
    return path


def write(path, data):
    if path.exists() and path.read_bytes() == data:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        pending = Path(temp.name)
        try:
            temp.write(data)
            temp.close()
            if path.exists():
                pending.chmod(stat.S_IMODE(path.stat().st_mode))
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def write_json(path, value):
    write(path, (json.dumps(value, indent=2) + "\n").encode())


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise HarnessError(f"Cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise HarnessError(f"{path} must contain a JSON object")
    return data


def detect(root):
    found = {
        profile
        for profile, patterns in {
            "elixir": ("mix.exs",),
            "dotnet": ("*.sln", "*.slnx", "*.csproj", "*.fsproj", "*.vbproj"),
            "haskell": ("*.cabal", "cabal.project"),
            "python": ("pyproject.toml", "setup.py"),
        }.items()
        if any(any(root.glob(pattern)) for pattern in patterns)
    }
    if len(found) > 1:
        raise HarnessError("Multiple stacks detected; choose --profile explicitly")
    return next(iter(found), "generic")


def checks(root):
    config = read_json(project_path(root, CONFIG))
    if type(config.get("schema")) is not int or config["schema"] != 1:
        raise HarnessError(f"{CONFIG}: expected schema 1")
    entries = config.get("checks")
    if not isinstance(entries, list) or not entries:
        raise HarnessError(f"{CONFIG}: configure at least one check before verifying")
    seen = set()
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise HarnessError(f"{CONFIG}: each check must be an object")
        name, argv = entry.get("name"), entry.get("argv")
        timeout = entry.get("timeout_seconds", 300)
        if not isinstance(name, str) or not SLUG.fullmatch(name) or name in seen:
            raise HarnessError(f"{CONFIG}: check names must be unique slugs")
        if (not isinstance(argv, list) or not argv or not argv[0]
                or not all(isinstance(arg, str) and "\0" not in arg for arg in argv)):
            raise HarnessError(f"{CONFIG}: {name} needs a nonempty argument array")
        if type(timeout) is not int or timeout < 1:
            raise HarnessError(f"{CONFIG}: {name} needs a positive timeout_seconds")
        result.append((name, argv, timeout))
        seen.add(name)
    return result


def managed_agents(path):
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    if BEGIN not in text and END not in text:
        separation = "" if not text or text.endswith("\n\n") else "\n" if text.endswith("\n") else "\n\n"
        return text + separation + GUIDANCE + "\n"
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) > text.index(END):
        raise HarnessError("AGENTS.md has invalid harness markers; repair them first")
    return text[:text.index(BEGIN)] + GUIDANCE + text[text.index(END) + len(END):]


def init(root, args):
    engine, config, agents = (project_path(root, name) for name in (ENGINE, CONFIG, "AGENTS.md"))
    if SOURCE == root / "engine/harness.py":
        raise HarnessError("The harness source repo is already configured; run init in a project repo")
    if config.exists() and args.profile:
        if args.profile != read_json(config).get("profile"):
            raise HarnessError(f"{CONFIG} exists; edit project checks directly to change profiles")
    guide = managed_agents(agents)
    starter = {
        "docs/ARCHITECTURE.md": "# Architecture\n\nDescribe the system, entry points, and boundaries here.\n",
        "docs/adr/README.md": "# Decisions\n\nRecord durable decisions and their trade-offs here.\n",
    }
    starters = [(project_path(root, name), content) for name, content in starter.items()]
    if not config.exists():
        profile = args.profile or detect(root)
        entries = [{"name": name, "argv": argv} for name, argv in PROFILES[profile]]
        write_json(config, {"schema": 1, "profile": profile, "checks": entries})
    if not engine.exists():
        write(engine, SOURCE.read_bytes())
    write(agents, guide.encode())
    for path, content in starters:
        if not path.exists():
            write(path, content.encode())
    print(f"Harness initialized in {root}; review {CONFIG} before running verify.")


def upgrade(root, _args):
    engine, agents = (project_path(root, name) for name in (ENGINE, "AGENTS.md"))
    if not engine.is_file() or not project_path(root, CONFIG).is_file():
        raise HarnessError("Run init before upgrading")
    if SOURCE == engine:
        raise HarnessError("Run upgrade with engine/harness.py from a reviewed harness checkout")
    guide = managed_agents(agents)
    write(engine, SOURCE.read_bytes())
    write(agents, guide.encode())
    print(f"Vendored harness {VERSION}; review the Git diff before committing.")


def task_dir(root, ident):
    return project_path(root, f"tasks/{ident}")


def read_task(root, ident):
    task = read_json(project_path(root, f"tasks/{ident}/task.json"))
    if (task.get("id") != ident or task.get("status") not in tuple(NEXT_STATUS)
            or task.get("track") not in ("small", "feature")
            or not isinstance(task.get("title"), str)):
        raise HarnessError(f"Invalid task record for {ident}")
    return task


def task_new(root, args):
    if not args.title.strip():
        raise HarnessError("The task title cannot be blank")
    folder = task_dir(root, args.id)
    folder.mkdir(parents=True)
    write_json(folder / "task.json", {
        "id": args.id, "title": args.title, "track": args.track, "status": "planned",
    })
    design = "\n## Design and rollout\n\nOutline decisions, trade-offs, and migration if relevant.\n" if args.track == "feature" else ""
    write(folder / "BRIEF.md", ("# Brief\n\n## Goal and scope\n\n## Acceptance criteria\n" + design).encode())
    write(folder / "HANDOFF.md", b"# Handoff\n\n## Changes and evidence\n\n## Review and disposition\n")
    print(folder.relative_to(root))


def task_show(root, args):
    print(json.dumps(read_task(root, args.id), indent=2))


def task_list(root, _args):
    folder = project_path(root, "tasks")
    for entry in sorted(folder.glob("*/task.json")):
        ident = entry.parent.name
        if SLUG.fullmatch(ident):
            task = read_task(root, ident)
            print(f"{ident}\t{task['status']}\t{task['title']}")


def require_task_branch(root, ident):
    expected = f"harness/{ident}"
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip().decode()
    if branch != expected:
        raise HarnessError(f"Switch to the task worktree on {expected}")


def fingerprint(root, ident):
    ignored = f"tasks/{ident}/".encode()
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    digest = hashlib.sha256()
    for name in sorted(set(paths.split(b"\0")) - {b""}):
        if name.startswith(ignored):
            continue
        path = root / os.fsdecode(name)
        # A tracked directory can be replaced locally by a symlink.
        if any(parent.is_symlink() for parent in path.parents if parent.is_relative_to(root)):
            raise HarnessError(f"Cannot record evidence through a symlinked directory: {path}")
        file_digest = hashlib.sha256()
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            kind = b"missing"
        else:
            if stat.S_ISLNK(mode):
                kind = b"symlink"
                file_digest.update(os.fsencode(os.readlink(path)))
            elif stat.S_ISREG(mode):
                kind = b"executable" if mode & stat.S_IXUSR else b"file"
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        file_digest.update(chunk)
            else:
                raise HarnessError(f"Cannot record evidence for {path}; expected a file, not a submodule or special file")
        digest.update(name + b"\0" + kind + b"\0" + file_digest.digest())
    return digest.hexdigest()


def task_status(root, args):
    task = read_task(root, args.id)
    require_task_branch(root, args.id)
    old, new = task["status"], args.status
    if new not in NEXT_STATUS[old]:
        raise HarnessError(f"Not a valid transition: {old} -> {new}")
    if new in ("in-review", "done"):
        evidence = project_path(root, f"tasks/{args.id}/evidence.json")
        if not evidence.exists():
            raise HarnessError(f"Run verify --task {args.id} first")
        result = read_json(evidence)
        if (result.get("passed") is not True or result.get("task") != args.id
                or result.get("engine") != VERSION
                or result.get("fingerprint") != fingerprint(root, args.id)):
            raise HarnessError(f"Passing evidence is missing or stale; rerun verify --task {args.id}")
    task["status"] = new
    write_json(project_path(root, f"tasks/{args.id}/task.json"), task)
    print(f"{args.id}: {old} -> {new}")


def verify(root, args):
    evidence_path = None
    if args.task:
        read_task(root, args.task)
        require_task_branch(root, args.task)
        evidence_path = project_path(root, f"tasks/{args.task}/evidence.json")
        record = {"task": args.task, "engine": VERSION, "passed": False}
        write_json(evidence_path, record)
        before = fingerprint(root, args.task)
    results = {}
    for name, argv, timeout in checks(root):
        print(f"[{name}] {argv!r}", flush=True)
        try:
            code = subprocess.run(argv, cwd=root, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            print(f"[{name}] timed out after {timeout}s", file=sys.stderr)
            code = 124
        except OSError as error:
            print(f"[{name}] {error}", file=sys.stderr)
            code = 126
        results[name] = code
        print(f"[{name}] {'PASS' if code == 0 else f'FAIL ({code})'}", flush=True)
    passed = all(code == 0 for code in results.values())
    if evidence_path is not None:
        if before != fingerprint(root, args.task):
            print("Project inputs changed during verification; rerun on a stable snapshot.", file=sys.stderr)
            passed = False
        record.update(passed=passed, fingerprint=before, checks=results)
        write_json(evidence_path, record)
        print(evidence_path.relative_to(root))
    return 0 if passed else 1


def worktree_path(root, ident):
    first = git(root, "worktree", "list", "--porcelain", "-z").split(b"\0", 1)[0]
    primary = Path(os.fsdecode(first[len(b"worktree "):]))
    return project_path(primary.parent, f"{primary.name}.worktrees/{ident}")


def worktree_new(root, args):
    if args.base is None and git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise HarnessError("Commit or stash pending changes, or choose an explicit --base")
    path = worktree_path(root, args.id)
    if path.exists():
        raise HarnessError(f"Worktree path already exists: {path}")
    base = git(root, "rev-parse", "--verify", "--end-of-options", (args.base or "HEAD") + "^{commit}")
    git(root, "worktree", "add", "-b", f"harness/{args.id}", str(path), base.strip().decode("ascii"))
    print(path)


def worktree_list(root, _args):
    sys.stdout.buffer.write(git(root, "worktree", "list"))


def worktree_remove(root, args):
    path = worktree_path(root, args.id)
    if root == path:
        raise HarnessError("Run worktree remove from a different checkout")
    if not path.is_dir() or os.fsdecode(git(path, "rev-parse", "--show-toplevel").rstrip(b"\n")) != str(path):
        raise HarnessError(f"No task worktree at {path}")
    require_task_branch(path, args.id)
    git(root, "worktree", "remove", str(path))
    print(f"Removed {path}; kept branch harness/{args.id}")


def feedback_new(root, args):
    path = project_path(root, f"feedback/pending/{args.id}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        file.write(f"# {args.title}\n\n## Friction observed\n\n## Reusable improvement\n\n## How to verify it\n")
    print(path.relative_to(root))


def feedback_list(root, _args):
    for path in sorted(project_path(root, "feedback/pending").glob("*.md")):
        print(path.relative_to(root))


def doctor(root, _args):
    print(f"Harness {VERSION} in {root}")
    missing = False
    for name, argv, _ in checks(root):
        executable = argv[0]
        if os.path.dirname(executable):
            path = root / executable
            available = path.is_file() and os.access(path, os.X_OK)
        else:
            available = shutil.which(executable) is not None
        print(f"[{name}] {executable}: {'available' if available else 'missing'}")
        missing |= not available
    return 1 if missing else 0


def slug(value):
    if len(value) > 64 or not SLUG.fullmatch(value):
        raise argparse.ArgumentTypeError("expected a lowercase slug of at most 64 characters")
    return value


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--version", action="version", version=VERSION)
    commands = cli.add_subparsers(dest="command", required=True)

    def command(group, name, handler, help_text, *, ident=False):
        sub = group.add_parser(name, help=help_text)
        sub.set_defaults(handler=handler)
        if ident:
            sub.add_argument("id", type=slug)
        return sub

    command(commands, "init", init, "adopt the harness in this Git repo").add_argument("--profile", choices=PROFILES)
    command(commands, "upgrade", upgrade, "refresh managed files from this engine")
    command(commands, "doctor", doctor, "check whether verification tools are available")
    command(commands, "verify", verify, "run project checks").add_argument("--task", type=slug)
    command(commands, "version", lambda _root, _args: print(VERSION), "print engine version")

    tasks = commands.add_parser("task", help="manage task records").add_subparsers(required=True)
    new = command(tasks, "new", task_new, "create a task record", ident=True)
    new.add_argument("--title", required=True)
    new.add_argument("--track", choices=("small", "feature"), default="small")
    command(tasks, "list", task_list, "list task records")
    command(tasks, "show", task_show, "show task metadata", ident=True)
    status = command(tasks, "status", task_status, "move a task to its next status", ident=True)
    status.add_argument("status", choices=NEXT_STATUS)

    trees = commands.add_parser("worktree", help="manage isolated task checkouts").add_subparsers(required=True)
    command(trees, "new", worktree_new, "create a worktree and task branch", ident=True).add_argument("--base")
    command(trees, "list", worktree_list, "list Git worktrees")
    command(trees, "remove", worktree_remove, "remove a clean task worktree", ident=True)

    feedback = commands.add_parser("feedback", help="record reusable workflow improvements").add_subparsers(required=True)
    command(feedback, "new", feedback_new, "record feedback locally", ident=True).add_argument("--title", required=True)
    command(feedback, "list", feedback_list, "list pending feedback")
    return cli


def main():
    args = parser().parse_args()
    try:
        return args.handler(None if args.command == "version" else repo_root(), args) or 0
    except (HarnessError, OSError, UnicodeError) as error:
        print(f"harness: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
