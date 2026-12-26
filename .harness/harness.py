#!/usr/bin/env python3
"""Project-local workflow and verification for agent-assisted coding."""

import argparse
import datetime
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time


VERSION = "0.13.0"
SOURCE = Path(__file__).resolve()
ENGINE = ".harness/harness.py"
CONFIG = "harness.json"
RECORDS = ".harness/tasks"
STATE = ".harness/state"
IGNORE = b"state/\n"
DEFAULT_BRANCH = "iarekk/{id}"
CURRENT = object()
BEGIN = "<!-- agent-harness:begin -->"
END = "<!-- agent-harness:end -->"
GUIDANCE = """{begin}
# Agent workflow

- Read `docs/ARCHITECTURE.md` and the relevant `docs/adr/` entries first.
- Each task's `BRIEF.md` and `HANDOFF.md` are committed on its branch under `.harness/tasks/<id>/`.
  They are public: no secrets, local paths, or private data. Status and evidence stay local in the
  primary checkout under `.harness/state/<id>/`, which Git ignores.
- Use one Git worktree per task. Run `python3 .harness/harness.py --help`.
- Lifecycle: planned -> in-progress -> in-review -> in-uat -> ready -> in-pr -> merged, or abandoned.
- Verify with the project's checks. A separate reviewer checks the diff against the brief.
- After a clean review, commit and move to `in-uat`: a separate acceptance role runs the scenarios in
  `docs/UAT.md` against the acceptance criteria on the committed snapshot, without editing product code.
  Record the result in `HANDOFF.md` under `## User acceptance` and with `task uat passed|failed|skipped`
  (failed and skipped need `--reason`); `ready` and `in-pr` need a current passed or skipped result.
- High-risk changes (auth, payments, data-deletion, secrets, migrations, production-config,
  major-version) need the user's explicit agreement, recorded in the brief's "Risk and approvals"
  section with `task approve` before the work. Paths configured under `approvals` in `harness.json`
  block `ready` and `in-pr` until the committed brief records an approval for their category.
- When `harness.json` configures `version`, `ready` and `in-pr` (and CI, via `version check`) require
  exactly one version step for any change outside the exempt paths; a major step also needs a
  `major-version` approval in a task brief changed on the branch. The brief states the planned level.
- Git policy (default; users need not restate it): commit task work only to the task's recorded
  branch, locally and without asking: the brief when the task starts, the work once the independent
  review has no blocking findings, and the handoff once acceptance is recorded. Push it and open or update its pull request when the user asks for a PR or for PR feedback
  to be addressed. Merge only when the user asks: squash merge after required checks and approvals
  pass, never bypassing branch protection. Never force-push or rewrite shared branches.
{end}""".format(begin=BEGIN, end=END)

PROFILES = {
    "generic": [],
    "python": [("test", ["python3", "-m", "unittest", "discover", "-s", "tests"])],
    "elixir": [("format", ["mix", "format", "--check-formatted"]), ("test", ["mix", "test"])],
    "dotnet": [("test", ["dotnet", "test"])],
    "haskell": [("build", ["cabal", "build", "all"]), ("test", ["cabal", "test", "all"])],
}
NEXT_STATUS = {
    "planned": {"in-progress", "abandoned"},
    "in-progress": {"in-review", "abandoned"},
    "in-review": {"in-progress", "in-uat", "abandoned"},
    "in-uat": {"in-progress", "ready", "abandoned"},
    "ready": {"in-progress", "in-pr", "abandoned"},
    "in-pr": {"in-progress", "merged", "abandoned"},
    "merged": set(),
    "abandoned": {"in-progress"},
}
NEEDS_EVIDENCE = {"in-review", "in-uat", "ready", "in-pr"}
NEEDS_CLEAN = {"in-uat", "ready", "in-pr"}
NEEDS_GATES = {"ready", "in-pr"}
UAT_OUTCOMES = ("passed", "failed", "skipped")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
CATEGORIES = ("auth", "payments", "data-deletion", "secrets", "migrations", "production-config", "major-version")
RISK_HEADING = "## Risk and approvals"
GOAL_HEADING = "## Goal and scope"
BUDGET_PREFIX = "- Budget: "
# The coordinator fills in "## Time and usage" in a fixed format; later estimates parse it.
HANDOFF_STUB = (b"# Handoff\n\n## Changes and evidence\n\n## Review and disposition\n\n## User acceptance\n\n"
                b"## Time and usage\n")
# Statuses whose time counts towards a task's elapsed time; the others mostly wait on people or CI.
TIMED = ("in-progress", "in-review", "in-uat")
UNLIMITED = "unlimited"
KEEP = object()
APPROVAL = re.compile(r"- Approved: ([a-z-]+) by \S.* on \d{4}-\d{2}-\d{2}(?:: .*)?")
VERSION_EXEMPT = [".harness/**", CONFIG, "AGENTS.md", "docs/**", "*.md"]
# Number of numeric components, and how many leading components form the major part.
SCHEMES = {"semver": (3, 1), "pvp": (4, 2)}
LEVELS = {"semver": ("major", "minor", "patch"), "pvp": ("major", "major", "minor", "patch")}


class HarnessError(Exception):
    pass


class VersionGateError(HarnessError):
    """The branch's version bump fails the gate; version check exits 1 on it."""


def git(cwd, *args, env=None):
    out = subprocess.run(
        ["git", *args], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env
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
    heartbeat_seconds(config)
    approval_rules(config)
    version_config(config)
    return result


def heartbeat_seconds(config):
    """How often verify reports a running check, in seconds (default 30)."""
    value = config.get("heartbeat_seconds", 30)
    if type(value) is not int or value < 1:
        raise HarnessError(f"{CONFIG}: heartbeat_seconds must be a positive integer")
    return value


def approval_rules(config):
    """Map each configured high-risk category to its path globs; fnmatchcase, so * also matches /."""
    rules = config.get("approvals", {})
    if not isinstance(rules, dict):
        raise HarnessError(f"{CONFIG}: approvals must map categories to lists of path globs")
    for category, globs in rules.items():
        if category not in CATEGORIES:
            raise HarnessError(f"{CONFIG}: unknown approvals category {category}; expected one of {', '.join(CATEGORIES)}")
        if not isinstance(globs, list) or not all(isinstance(glob, str) and glob for glob in globs):
            raise HarnessError(f"{CONFIG}: approvals {category} must be a list of path glob strings")
    return rules


def matches(path, globs):
    """The glob matching shared by the approvals and version configs: fnmatchcase, so * also matches /."""
    return any(fnmatchcase(path, glob) for glob in globs)


def version_config(config):
    """The version gate settings: None if absent, False if opted out, else {files, scheme, exempt}."""
    if "version" not in config:
        return None
    value = config["version"]
    if value is False:
        return False
    if not isinstance(value, dict) or set(value) - {"files", "scheme", "exempt"}:
        raise HarnessError(f"{CONFIG}: version must be false or an object with files, and optionally scheme and exempt")
    files = value.get("files")
    if not isinstance(files, list) or not files:
        raise HarnessError(f"{CONFIG}: version files must be a nonempty list of {{path, pattern}} objects")
    parsed = []
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {"path", "pattern"}:
            raise HarnessError(f"{CONFIG}: each version file must be an object with exactly path and pattern")
        path, pattern = entry["path"], entry["pattern"]
        if (not isinstance(path, str) or not path or path.startswith("/") or "\\" in path or "\0" in path
                or any(part in ("", ".", "..") for part in path.split("/"))):
            raise HarnessError(f"{CONFIG}: version file path {path!r} must be a relative path inside the repository")
        if not isinstance(pattern, str):
            raise HarnessError(f"{CONFIG}: version pattern for {path} must be a string")
        try:
            regex = re.compile(pattern, re.MULTILINE)
        except re.error as error:
            raise HarnessError(f"{CONFIG}: version pattern for {path} is invalid: {error}") from error
        if regex.groups != 1:
            raise HarnessError(f"{CONFIG}: version pattern for {path} must have exactly one capture group")
        parsed.append((path, regex))
    scheme = value.get("scheme", "semver")
    if scheme not in SCHEMES:
        raise HarnessError(f"{CONFIG}: version scheme must be one of {', '.join(SCHEMES)}")
    exempt = value.get("exempt", VERSION_EXEMPT)
    if not isinstance(exempt, list) or not all(isinstance(glob, str) and glob for glob in exempt):
        raise HarnessError(f"{CONFIG}: version exempt must be a list of path glob strings")
    return {"files": parsed, "scheme": scheme, "exempt": exempt}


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
    starters = [(project_path(root, name), content) for name, content in STARTERS.items()]
    if not config.exists():
        profile = args.profile or detect(root)
        entries = [{"name": name, "argv": argv} for name, argv in PROFILES[profile]]
        write_json(config, {"schema": 1, "profile": profile, "checks": entries})
    if not engine.exists():
        write(engine, SOURCE.read_bytes())
    write(project_path(root, ".harness/.gitignore"), IGNORE)
    if not agents.exists() or BEGIN not in agents.read_bytes().decode("utf-8"):
        write(agents, guide.encode())
    for path, content in starters:
        if not path.exists():
            write(path, content.encode())
    print(f"Harness initialized in {root}; review {CONFIG} before running verify.")
    protected, detail = branch_protection(root)
    if protected is not True:
        state = "is missing" if protected is False else "could not be confirmed"
        print(f"Warning: default branch protection {state} ({detail}). Agents rely on it to block direct pushes.")


def upgrade(root, _args):
    engine, agents = (project_path(root, name) for name in (ENGINE, "AGENTS.md"))
    if not engine.is_file() or not project_path(root, CONFIG).is_file():
        raise HarnessError("Run init before upgrading")
    if SOURCE == engine:
        raise HarnessError("Run upgrade with engine/harness.py from a reviewed harness checkout")
    guide = managed_agents(agents)
    local = local_records(root)
    active = [ident for ident, status in local if status in ACTIVE]
    if active:
        raise HarnessError(f"Finish or abandon active tasks before upgrading: {', '.join(active)}")
    state = project_path(primary_checkout(root), STATE)
    clashes = [ident for ident, _ in local if (state / ident).exists()]
    if clashes:
        raise HarnessError(f"Task state already exists for {', '.join(clashes)} under {state}")
    write(engine, SOURCE.read_bytes())
    write(project_path(root, ".harness/.gitignore"), IGNORE)
    write(agents, guide.encode())
    uat = project_path(root, UAT_DOC)
    if not uat.exists():
        write(uat, STARTERS[UAT_DOC].encode())
        print(f"Added {UAT_DOC}; describe how users run the product there")
    records = project_path(primary_checkout(root), RECORDS)
    for ident, _ in local:
        state.mkdir(parents=True, exist_ok=True)
        (records / ident).rename(state / ident)
        print(f"Moved local task record {ident} to {STATE}/{ident}")
    if local and not any(records.iterdir()):
        records.rmdir()
    print(f"Vendored harness {VERSION}; review the Git diff before committing.")
    legacy = legacy_records(root)
    if legacy:
        print(f"Obsolete committed task records: {', '.join('tasks/' + name for name in legacy)}. "
              "Remove them with git rm -r in this upgrade's pull request.")


def primary_checkout(root):
    first = git(root, "worktree", "list", "--porcelain", "-z").split(b"\0", 1)[0]
    return Path(os.fsdecode(first[len(b"worktree "):]))


def local_records(root):
    """(id, status) of engine 0.4.0 records: untracked task.json under .harness/tasks/ in the primary checkout."""
    primary = primary_checkout(root)
    folder = project_path(primary, RECORDS)
    if not folder.is_dir():
        return []
    tracked = {os.fsdecode(name) for name in git(primary, "ls-files", "-z", "--", RECORDS).split(b"\0") if name}
    found = []
    for path in sorted(folder.glob("*/task.json")):
        if f"{RECORDS}/{path.parent.name}/task.json" in tracked or path.parent.is_symlink():
            continue
        try:
            status = read_json(path).get("status")
        except HarnessError:
            status = None
        found.append((path.parent.name, status))
    return found


ACTIVE = ("in-progress", "in-review", "in-uat", "ready", "in-pr")


def task_dir(root, ident):
    """Local, ignored machine state shared by every worktree: task.json and evidence.json."""
    return project_path(primary_checkout(root), f"{STATE}/{ident}")


def documents_dir(root, ident):
    """Committed documents on the task branch: BRIEF.md and HANDOFF.md."""
    return project_path(root, f"{RECORDS}/{ident}")


def branch_worktree(root, branch):
    """The checkout that has the branch checked out, if any."""
    path = None
    for line in git(root, "worktree", "list", "--porcelain", "-z").split(b"\0"):
        if line.startswith(b"worktree "):
            path = Path(os.fsdecode(line[len(b"worktree "):]))
        elif line == b"branch refs/heads/" + branch.encode():
            return path
    return None


def current_branch(root):
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip().decode()
    if branch == "HEAD":
        raise HarnessError("Check out the task branch; HEAD is detached")
    return branch


def history_time(text):
    """A history entry's time as an aware datetime, or None if it isn't a timezone-aware ISO-8601 string."""
    try:
        moment = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo is not None else None


def valid_history(history):
    return isinstance(history, list) and all(
        isinstance(entry, dict) and entry.get("status") in tuple(NEXT_STATUS) and history_time(entry.get("at")) is not None
        for entry in history)


def valid_budget(budget):
    return isinstance(budget, dict) and all(
        key in budget and (budget[key] is None or (type(budget[key]) is int and budget[key] > 0))
        for key in ("minutes", "tokens"))


def read_task(root, ident):
    """The task's record; history and budget are optional so records from engines before 0.10.0 stay valid."""
    task = read_json(task_dir(root, ident) / "task.json")
    if (task.get("id") != ident or task.get("status") not in tuple(NEXT_STATUS)
            or task.get("track") not in ("small", "feature")
            or not isinstance(task.get("title"), str) or not isinstance(task.get("branch"), str)
            or ("history" in task and not valid_history(task["history"]))
            or ("budget" in task and not valid_budget(task["budget"]))):
        raise HarnessError(f"Invalid task record for {ident}")
    return task


def history_entry(status):
    return {"status": status, "at": utc_iso(time.time())}


def elapsed_seconds(task):
    """Seconds spent in the timed statuses, an open interval counting up to now; None without a history."""
    history = task.get("history")
    if history is None:
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    total = 0.0
    for index, entry in enumerate(history):
        if entry["status"] not in TIMED:
            continue
        end = history_time(history[index + 1]["at"]) if index + 1 < len(history) else now
        total += max((end - history_time(entry["at"])).total_seconds(), 0)
    return int(total)


def budget_value(text):
    """A positive integer, or None for unlimited."""
    if text == UNLIMITED:
        return None
    if not re.fullmatch(r"[1-9][0-9]*", text):
        raise argparse.ArgumentTypeError(f"expected a positive integer or {UNLIMITED}, not {text!r}")
    return int(text)


def budget_line(budget):
    minutes, tokens = budget["minutes"], budget["tokens"]
    if minutes is None and tokens is None:
        return f"{BUDGET_PREFIX}{UNLIMITED}"
    time_part = "unlimited time" if minutes is None else f"{minutes} minutes"
    token_part = "unlimited tokens" if tokens is None else f"{tokens} tokens"
    return f"{BUDGET_PREFIX}{time_part}, {token_part}"


def all_tasks(root):
    for entry in sorted(project_path(primary_checkout(root), STATE).glob("*/task.json")):
        if SLUG.fullmatch(entry.parent.name):
            yield read_task(root, entry.parent.name)


def task_new(root, args):
    if not args.title.strip():
        raise HarnessError("The task title cannot be blank")
    if primary_checkout(root) == root:
        raise HarnessError("Create the task from its worktree; run worktree new first")
    branch = current_branch(root)
    if any(task["branch"] == branch for task in all_tasks(root)):
        raise HarnessError(f"Another task already uses {branch}")
    documents, folder = documents_dir(root, args.id), task_dir(root, args.id)
    if documents.exists():
        raise HarnessError(f"{RECORDS}/{args.id} already exists on this branch; task ids are permanent, choose another")
    if folder.exists():
        raise HarnessError(f"Task {args.id} already has local state in {folder}")
    folder.mkdir(parents=True)
    budgeted = args.time_budget is not KEEP or args.token_budget is not KEEP
    budget = {"minutes": None if args.time_budget is KEEP else args.time_budget,
              "tokens": None if args.token_budget is KEEP else args.token_budget}
    record = {"id": args.id, "title": args.title, "track": args.track, "status": "planned", "branch": branch}
    if args.base:
        record["base"] = args.base
    record["budget"] = budget
    record["history"] = [history_entry("planned")]
    write_json(folder / "task.json", record)
    design = "\n## Design and rollout\n\nOutline decisions, trade-offs, and migration if relevant.\n" if args.track == "feature" else ""
    risk = f"\n{RISK_HEADING}\n\nNone.\n"
    goal = f"{GOAL_HEADING}\n\n" + (f"{budget_line(budget)}\n\n" if budgeted else "")
    documents.mkdir(parents=True)
    write(documents / "BRIEF.md", ("# Brief\n\n" + goal + "## Acceptance criteria\n" + risk + design).encode())
    write(documents / "HANDOFF.md", HANDOFF_STUB)
    print(documents)


def current_task(root):
    branch = current_branch(root)
    for task in all_tasks(root):
        if task["branch"] == branch:
            return task["id"]
    raise HarnessError(f"{branch} is not a task branch; name the task or switch to its worktree")


def task_show(root, args):
    ident = args.id or current_task(root)
    task = read_task(root, ident)
    tree = branch_worktree(root, task["branch"])
    task["documents"] = str(documents_dir(tree, ident)) if tree else f"{RECORDS}/{ident} on {task['branch']}"
    task["state"] = str(task_dir(root, ident))
    task["acceptance"] = acceptance(root, ident)
    task["progress"] = check_progress(root, ident)
    task["budget"] = task.get("budget") or {"minutes": None, "tokens": None}
    task["elapsed_seconds"] = elapsed_seconds(task)
    if task["budget"]["minutes"] is not None:
        # Advisory only: no transition or check ever refuses on it. Unknown (null) without a history.
        task["over_time"] = (None if task["elapsed_seconds"] is None
                             else task["elapsed_seconds"] > task["budget"]["minutes"] * 60)
    print(json.dumps(task, indent=2))


def check_progress(root, ident):
    """The check verify is running, stale once its last report is three intervals old; None if none."""
    path = task_dir(root, ident) / "evidence.json"
    try:
        progress = read_json(path).get("progress") if path.exists() else None
        last = datetime.datetime.fromisoformat(progress["last_progress"])
        interval = progress["heartbeat_seconds"]
        age = (datetime.datetime.now(datetime.timezone.utc) - last).total_seconds()
    except (HarnessError, TypeError, KeyError, ValueError, AttributeError):
        return None
    return {**progress, "stale": age > 3 * interval}


def acceptance(root, ident):
    """The recorded acceptance result, with whether it still matches the project inputs; None if not recorded."""
    path = task_dir(root, ident) / "uat.json"
    if not path.exists():
        return None
    result = read_json(path)
    tree = branch_worktree(root, read_task(root, ident)["branch"])
    current = (result.get("engine") == VERSION and tree is not None
               and result.get("fingerprint") == fingerprint(tree, ident))
    return {"outcome": result.get("outcome"), "reason": result.get("reason"), "current": current}


def task_list(root, _args):
    for task in all_tasks(root):
        print(f"{task['id']}\t{task['status']}\t{task['branch']}\t{task['title']}")


def risk_section(lines, heading=RISK_HEADING):
    """(start, end) line indexes of the body of the first section with this heading, or None."""
    for index, line in enumerate(lines):
        if line.rstrip() == heading:
            end = next((later for later in range(index + 1, len(lines)) if lines[later].startswith("## ")), len(lines))
            return index + 1, end
    return None


def approved_categories(text):
    lines = text.split("\n")
    section = risk_section(lines)
    if section is None:
        return set()
    return {match[1] for line in lines[section[0]:section[1]] if (match := APPROVAL.fullmatch(line.rstrip()))}


def task_approve(root, args):
    if args.category not in CATEGORIES:
        raise HarnessError(f"Unknown category {args.category}; expected one of {', '.join(CATEGORIES)}")
    who, note = args.by.strip(), (args.note or "").strip()
    if not who or len(who.splitlines()) > 1 or len(note.splitlines()) > 1:
        raise HarnessError("--by must be a nonblank name, and --by and --note must each be a single line")
    ident = args.task or current_task(root)
    read_task(root, ident)
    require_task_branch(root, ident)
    brief = documents_dir(root, ident) / "BRIEF.md"
    if not brief.is_file():
        raise HarnessError(f"{RECORDS}/{ident}/BRIEF.md is missing from this worktree")
    entry = f"- Approved: {args.category} by {who} on {datetime.date.today().isoformat()}" + (f": {note}" if note else "")
    # Split on \n only, so other line-break characters in the brief survive the rewrite unchanged.
    lines = brief.read_bytes().decode("utf-8").split("\n")
    if lines[-1] == "":
        lines.pop()
    section = risk_section(lines)
    if section is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", RISK_HEADING, "", entry]
    else:
        start, end = section
        if [line.strip() for line in lines[start:end] if line.strip()] == ["None."]:
            # The first approval replaces the template's lone placeholder.
            body = [line for line in lines[start:end] if line.strip() != "None."]
            lines[start:end] = body
            end = start + len(body)
        last = end
        while last > start and not lines[last - 1].strip():
            last -= 1
        insert = [entry] if last > start and lines[last - 1].startswith("- Approved: ") else ["", entry]
        if end < len(lines):
            insert.append("")
        lines[last:end] = insert
    write(brief, ("\n".join(lines) + "\n").encode())
    print(entry)
    print(f"Commit {RECORDS}/{ident}/BRIEF.md to record the approval")


def task_budget(root, args):
    if args.time is KEEP and args.tokens is KEEP:
        raise HarnessError("Give --time, --tokens, or both")
    ident = args.id or current_task(root)
    task = read_task(root, ident)
    require_task_branch(root, ident)
    brief = documents_dir(root, ident) / "BRIEF.md"
    if not brief.is_file():
        raise HarnessError(f"{RECORDS}/{ident}/BRIEF.md is missing from this worktree")
    budget = dict(task.get("budget") or {"minutes": None, "tokens": None})
    if args.time is not KEEP:
        budget["minutes"] = args.time
    if args.tokens is not KEEP:
        budget["tokens"] = args.tokens
    entry = budget_line(budget)
    # Split on \n only, so the rest of the brief survives the rewrite byte for byte.
    lines = brief.read_bytes().decode("utf-8").split("\n")
    section = risk_section(lines, GOAL_HEADING)
    if section is None:
        raise HarnessError(f"{RECORDS}/{ident}/BRIEF.md has no {GOAL_HEADING} heading; add it, then rerun task budget")
    start, end = section
    existing = next((index for index in range(start, end) if lines[index].startswith(BUDGET_PREFIX)), None)
    if existing is not None:
        lines[existing] = entry + ("\r" if lines[existing].endswith("\r") else "")
    else:
        insert = ["", entry]
        if start == len(lines) or lines[start].strip():
            insert.append("")
        lines[start:start] = insert
    task["budget"] = budget
    write_json(task_dir(root, ident) / "task.json", task)
    write(brief, "\n".join(lines).encode())
    print(entry)
    print(f"Commit {RECORDS}/{ident}/BRIEF.md to record the budget")


def approval_base(root, task):
    """The commit the task's changes are measured from: its base, else origin/HEAD, else the default local branch.

    A recorded base that doesn't resolve falls back to the default-branch candidates.
    """
    candidates = [task["base"], f"origin/{task['base']}"] if task.get("base") else []
    remote = default_branch(root)
    if remote:
        candidates.append(remote)
    local = run_quiet(root, "git", "config", "init.defaultBranch")
    candidates += [f"refs/heads/{name}" for name in (local, "main", "master") if name]
    for name in candidates:
        commit = run_quiet(root, "git", "rev-parse", "--verify", "--quiet", "--end-of-options", name + "^{commit}")
        if commit:
            return name, commit
    return None


def change_base(root, task, ref=None):
    """(name, merge-base commit) that the branch's changes are measured from, or None if no base resolves.

    An explicit ref must resolve; otherwise the task's base resolution applies (task may be {} for no task).
    """
    if ref:
        commit = run_quiet(root, "git", "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
        if not commit:
            raise HarnessError(f"Cannot resolve {ref}; fetch it first")
        base = ref, commit
    else:
        base = approval_base(root, task)
        if base is None:
            return None
    return base[0], git(root, "merge-base", base[1], "HEAD").strip().decode("ascii")


def changed_paths(root, fork):
    return [os.fsdecode(path) for path in
            git(root, "diff", "--name-only", "--no-renames", "-z", fork, "HEAD").split(b"\0") if path]


def base_approval_rules(root, fork):
    """The approvals config at the merge-base; absent or invalid there adds no rules."""
    try:
        config = json.loads(git(root, "show", f"{fork}:{CONFIG}").decode("utf-8"))
        return approval_rules(config) if isinstance(config, dict) else {}
    except (HarnessError, ValueError):
        return {}


def require_approvals(root, ident, task):
    """Fail unless the committed brief approves every configured category whose paths this task changes.

    The rules are the union of the base revision's and the branch's approvals, so a branch can't weaken its own gate.
    """
    config = project_path(root, CONFIG)
    branch_rules = approval_rules(read_json(config)) if config.exists() else {}
    base = change_base(root, task)
    if base is None:
        if branch_rules:
            raise HarnessError("Cannot find the task's base or the default branch to check approvals; "
                               "fetch origin or create the base branch locally")
        return
    name, fork = base
    rules = {}
    for source in (base_approval_rules(root, fork), branch_rules):
        for category, globs in source.items():
            merged = rules.setdefault(category, [])
            merged += [glob for glob in globs if glob not in merged]
    if not rules:
        return
    changed = [path for path in changed_paths(root, fork) if not path.startswith(f"{RECORDS}/")]
    try:
        brief = git(root, "show", f"HEAD:{RECORDS}/{ident}/BRIEF.md").decode("utf-8")
    except HarnessError:
        brief = ""
    approved = approved_categories(brief)
    missing = []
    for category, globs in rules.items():
        paths = [path for path in changed if matches(path, globs)]
        if paths and category not in approved:
            missing.append(f"{category} ({', '.join(paths)})")
    if missing:
        raise HarnessError(f"Changes since {name} need a recorded approval in the committed brief: "
                           f"{'; '.join(missing)}. Get the user's explicit agreement, run task approve, "
                           "and commit the brief")


def parse_version(text, scheme):
    """The numeric components of a plain version, or None; pre-release and build suffixes don't parse."""
    width = SCHEMES[scheme][0]
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){%d}" % (width - 1), text):
        return None
    return [int(part) for part in text.split(".")]


def plain_version(text, scheme):
    parts = parse_version(text, scheme)
    if parts is None:
        raise VersionGateError(f"{text} is not a plain {scheme} version "
                               f"({SCHEMES[scheme][0]} numbers; pre-release and build suffixes aren't supported)")
    return parts


def version_steps(parts, scheme):
    """Each single-step successor of a version, mapped to its level."""
    return {".".join(map(str, parts[:index] + [parts[index] + 1] + [0] * (len(parts) - index - 1))): level
            for index, level in enumerate(LEVELS[scheme])}


def single_version(found, label):
    """The one version that every (path, text) source yields; raise if any is missing or they disagree."""
    versions = {}
    for path, regex, text in found:
        if text is None:
            raise VersionGateError(f"Cannot read version file {path} {label}")
        match = regex.search(text)
        if not match or not match[1]:
            raise VersionGateError(f"No version matching {regex.pattern} in {path} {label}")
        versions[path] = match[1]
    if len(set(versions.values())) > 1:
        raise VersionGateError(f"Version files disagree {label}: "
                               + ", ".join(f"{path} {version}" for path, version in versions.items()))
    return next(iter(versions.values()))


def versions_at(root, files, revision, label, skip_absent=False):
    """The single version the files yield at a revision; with skip_absent, files absent there are left out
    and None means none exist."""
    found = []
    for path, regex in files:
        if skip_absent and run_quiet(root, "git", "cat-file", "-e", f"{revision}:{path}") is None:
            continue
        try:
            text = git(root, "show", f"{revision}:{path}").decode("utf-8")
        except (HarnessError, UnicodeError):
            text = None
        found.append((path, regex, text))
    return single_version(found, label) if found else None


def project_version_config(root):
    config = project_path(root, CONFIG)
    return version_config(read_json(config)) if config.exists() else None


def committed_version_config(root):
    """The version settings from HEAD's harness.json when it's committed, else from the working tree."""
    if run_quiet(root, "git", "cat-file", "-e", f"HEAD:{CONFIG}") is None:
        return project_version_config(root)
    try:
        config = json.loads(git(root, "show", f"HEAD:{CONFIG}").decode("utf-8"))
    except (ValueError, UnicodeError) as error:
        raise HarnessError(f"Cannot read {CONFIG} at HEAD: {error}") from error
    if not isinstance(config, dict):
        raise HarnessError(f"{CONFIG} at HEAD must contain a JSON object")
    return version_config(config)


def version_gate(root, task, ref=None):
    """Summarize the branch's version bump, or raise VersionGateError; None/False when not configured/opted out.

    Changes outside the exempt globs and task documents since the merge-base need exactly one version step;
    a major step also needs a major-version approval in a task brief changed on the branch. The settings come
    from the committed harness.json, so uncommitted edits can't change the gate's outcome.
    """
    settings = committed_version_config(root)
    if not settings:
        return settings
    base = change_base(root, task, ref)
    if base is None:
        raise VersionGateError("Cannot find the task's base or the default branch to check the version; "
                               "fetch origin, create the base branch locally, or pass --base")
    name, fork = base
    changed = changed_paths(root, fork)
    relevant = [path for path in changed
                if not path.startswith(f"{RECORDS}/") and not matches(path, settings["exempt"])]
    if not relevant:
        return f"Only exempt paths changed since {name}; no bump required"
    files, scheme = settings["files"], settings["scheme"]
    new = versions_at(root, files, "HEAD", "at HEAD")
    old = versions_at(root, files, fork, f"at the merge-base with {name}", skip_absent=True)
    if old is None:
        plain_version(new, scheme)
        return f"Version {new}; no base version at the merge-base with {name} to compare"
    if new == old:
        raise VersionGateError(f"Changes since {name} need a version bump from {old}: {', '.join(relevant)}")
    steps = version_steps(plain_version(old, scheme), scheme)
    plain_version(new, scheme)
    if new not in steps:
        raise VersionGateError(f"{old} -> {new} is not a single step; expected one of {', '.join(steps)}")
    if steps[new] == "major":
        briefs = [path for path in changed if re.fullmatch(re.escape(RECORDS) + r"/[^/]+/BRIEF\.md", path)]
        approved = False
        for path in briefs:
            try:
                approved |= "major-version" in approved_categories(git(root, "show", f"HEAD:{path}").decode("utf-8"))
            except (HarnessError, UnicodeError):
                pass
        if not approved:
            raise VersionGateError(f"{old} -> {new} is a major bump; it needs a major-version approval "
                                   f"(- Approved: major-version by ...) in the Risk and approvals section of a "
                                   f"{RECORDS}/<id>/BRIEF.md changed since {name}")
    return f"Version {old} -> {new} ({steps[new]}) since {name}"


def version_command(root, args):
    if args.action is None:
        print(VERSION)
        return 0
    task = {}
    if not args.base:
        try:
            task = read_task(root, current_task(root))
        except HarnessError:
            task = {}
    try:
        result = version_gate(root, task, args.base)
    except VersionGateError as error:
        print(f"harness: {error}", file=sys.stderr)
        return 1
    print({None: f"No version gate configured in {CONFIG}", False: f"Version gate opted out in {CONFIG}"}
          .get(result, result))
    return 0


def require_task_branch(root, ident):
    expected = read_task(root, ident)["branch"]
    if current_branch(root) != expected:
        raise HarnessError(f"Switch to the task worktree on {expected}")


def fingerprint(root, ident):
    """Hash project inputs, skipping only this task's documents and the local state folder."""
    documents = re.compile(re.escape(f"{RECORDS}/{ident}/").encode() + rb"[^/]+\.md")
    state = f"{STATE}/".encode()
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    digest = hashlib.sha256()
    for name in sorted(set(paths.split(b"\0")) - {b""}):
        if name.startswith(state) or documents.fullmatch(name):
            continue
        path = root / os.fsdecode(name)
        # A tracked directory can be replaced locally by a symlink.
        for parent in path.parents:
            if os.name == "nt" and not parent.is_relative_to(root):
                break
            if parent.is_symlink():
                raise HarnessError(f"Cannot record evidence through a symlinked directory: {path}")
            if parent == root:
                break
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
    if args.status is None:
        args.id, args.status = None, args.id
    if args.status not in NEXT_STATUS:
        raise HarnessError(f"Unknown status {args.status}; expected one of {', '.join(NEXT_STATUS)}")
    if args.id is not None and not SLUG.fullmatch(args.id):
        raise HarnessError(f"Invalid task id {args.id}")
    args.id = args.id or current_task(root)
    task = read_task(root, args.id)
    require_task_branch(root, args.id)
    old, new = task["status"], args.status
    if new not in NEXT_STATUS[old]:
        raise HarnessError(f"Not a valid transition: {old} -> {new}")
    if new in NEEDS_CLEAN and git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise HarnessError(f"Commit the task work on {task['branch']} first")
    if new in NEEDS_GATES:
        require_approvals(root, args.id, task)
        version_gate(root, task)
    if new in NEEDS_EVIDENCE:
        require_evidence(root, args.id)
    if new in NEEDS_GATES:
        require_acceptance(root, args.id, old)
    task["status"] = new
    # A record from an engine before 0.10.0 starts its history here.
    task.setdefault("history", []).append(history_entry(new))
    write_json(task_dir(root, args.id) / "task.json", task)
    print(f"{args.id}: {old} -> {new}")


def require_acceptance(root, ident, old):
    """Raise unless uat.json holds a passed or skipped result for the current engine and project inputs."""
    path = task_dir(root, ident) / "uat.json"
    result = read_json(path) if path.exists() else None
    current = (result is not None and result.get("outcome") in ("passed", "skipped")
               and result.get("engine") == VERSION and result.get("fingerprint") == fingerprint(root, ident))
    if current:
        return
    if old != "in-uat":
        raise HarnessError(f"The acceptance result for {ident} is missing or stale and task uat runs only in in-uat; "
                           "return to in-progress and repeat verification, review and acceptance")
    if result is None:
        raise HarnessError(f"Record the acceptance result first: task uat passed|failed|skipped --task {ident}")
    if result.get("outcome") not in ("passed", "skipped"):
        raise HarnessError(f"Acceptance {result.get('outcome')}; return to in-progress, fix it, and repeat review "
                           "and acceptance")
    raise HarnessError("The acceptance result is stale: project inputs or the engine changed since it was "
                       "recorded; rerun acceptance and task uat")


def require_evidence(root, ident):
    """Return the fingerprint of passing evidence that matches the current project inputs, or raise."""
    evidence = task_dir(root, ident) / "evidence.json"
    if not evidence.exists():
        raise HarnessError(f"Run verify --task {ident} first")
    result = read_json(evidence)
    if (result.get("passed") is not True or result.get("task") != ident
            or result.get("engine") != VERSION
            or result.get("fingerprint") != fingerprint(root, ident)):
        raise HarnessError(f"Passing evidence is missing or stale; rerun verify --task {ident}")
    return result["fingerprint"]


def task_uat(root, args):
    reason = (args.reason or "").strip()
    if args.outcome in ("failed", "skipped") and not reason:
        raise HarnessError(f"Acceptance {args.outcome} needs --reason")
    ident = args.task or current_task(root)
    task = read_task(root, ident)
    require_task_branch(root, ident)
    if task["status"] != "in-uat":
        raise HarnessError(f"Move {ident} to in-uat before recording acceptance; it is {task['status']}")
    try:
        current = require_evidence(root, ident)
    except HarnessError as error:
        raise HarnessError(f"Project inputs changed since verification, so acceptance didn't test the reviewed "
                           f"snapshot; remove or revert the changes (keep artifacts under {STATE}/{ident}/uat/), "
                           f"or return to in-progress ({error})") from error
    write_json(task_dir(root, ident) / "uat.json",
               {"outcome": args.outcome, "reason": reason or None, "fingerprint": current, "engine": VERSION})
    print(f"{ident}: acceptance {args.outcome}" + (f" ({reason})" if reason else ""))


# Settings that would make the patch depend on the user's Git config, or write outside the temporary index.
PATCH_CONFIG = ("-c", "core.fsmonitor=false", "-c", "core.splitIndex=false", "-c", "core.untrackedCache=false")
PATCH_FORMAT = ("--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--no-relative",
                "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/")


def include_path(root, text):
    """The repository-relative POSIX path of an --include argument, or raise naming it."""
    path = Path(os.path.normpath(Path.cwd() / text))
    real_root = Path(os.path.realpath(root))
    # The path itself may be a new symlink; only the directories leading to it must stay inside.
    if not path.is_relative_to(root) or (
            path != root and not Path(os.path.realpath(path.parent)).is_relative_to(real_root)):
        raise HarnessError(f"Cannot include {text}: it is outside the repository")
    if not os.path.lexists(path):
        raise HarnessError(f"Cannot include {text}: it does not exist")
    relative = path.relative_to(root).as_posix()
    if relative == ".git" or relative.startswith(".git/"):
        raise HarnessError(f"Cannot include {text}: it is inside the Git directory")
    # Paths read from stdin are literal, so glob characters in a file name don't widen the check.
    ignored = subprocess.run(["git", "check-ignore", "-q", "--stdin", "-z"], cwd=root,
                             input=os.fsencode(relative) + b"\0", stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if ignored.returncode not in (0, 1):
        raise HarnessError(os.fsdecode(ignored.stderr).strip() or f"Cannot check whether Git ignores {text}")
    if ignored.returncode == 0:
        raise HarnessError(f"Cannot include {text}: Git ignores it")
    return relative


def alternate(path):
    """An entry for GIT_ALTERNATE_OBJECT_DIRECTORIES, C-quoted when the separator or a quote would split it."""
    text = str(path)
    if os.pathsep in text or text.startswith('"'):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def review_patch(root, args):
    """Write the task's change against the merge-base with its base to .harness/state/<id>/review.patch.

    It stages into a copy of the worktree's index, with new objects in a temporary object directory, so the
    real index, working tree, refs and object store stay untouched. Never gates anything.
    """
    ident = args.task or current_task(root)
    task = read_task(root, ident)
    require_task_branch(root, ident)
    base = change_base(root, task, args.base)
    if base is None:
        raise HarnessError("Cannot find the task's base or the default branch; fetch origin, create the base "
                           "branch locally, or pass --base")
    name, fork = base
    includes = [include_path(root, text) for text in args.include]
    index = root / os.fsdecode(git(root, "rev-parse", "--git-path", "index").rstrip(b"\n"))
    objects = root / os.fsdecode(git(root, "rev-parse", "--git-path", "objects").rstrip(b"\n"))
    with tempfile.TemporaryDirectory(prefix="harness-review-") as scratch:
        scratch = Path(scratch)
        if index.exists():
            # Keep the index's mtime: Git compares it with entry mtimes to catch racily clean files.
            shutil.copy2(index, scratch / "index")
        (scratch / "objects").mkdir()
        previous = os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")
        env = {**os.environ, "GIT_INDEX_FILE": str(scratch / "index"),
               "GIT_OBJECT_DIRECTORY": str(scratch / "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.pathsep.join(
                   [alternate(objects.resolve())] + ([previous] if previous else []))}

        def staged(*argv):
            return git(root, *PATCH_CONFIG, *argv, env=env)

        if not index.exists():
            # Without an index, start from HEAD so committed files aren't reported as deleted.
            staged("read-tree", "HEAD")
        staged("add", "-u")
        if includes:
            staged("--literal-pathspecs", "add", "--", *includes)
        binary = ("--binary", "--full-index") if args.binary else ()
        # Fixed context so diff.context can't write hunks git apply rejects; only here, as -U implies --patch.
        patch = staged("diff", "--cached", *PATCH_FORMAT, "--unified=3", *binary, fork, "--")
        raw = staged("diff", "--cached", "--raw", "-z", *PATCH_FORMAT, fork, "--").split(b"\0")
        numstat = staged("diff", "--cached", "--numstat", "-z", *PATCH_FORMAT, fork, "--").split(b"\0")
        left = [os.fsdecode(path) for path in
                staged("ls-files", "-z", "--others", "--exclude-standard").split(b"\0") if path]
    binaries = {entry.split(b"\t", 2)[2] for entry in numstat if entry.startswith(b"-\t-\t")}
    files = []
    for header, path in zip(raw[0::2], raw[1::2]):
        if not header.startswith(b":"):
            continue
        old_mode, new_mode, *_, status = header[1:].decode("ascii").split()
        note = f" (mode {old_mode} -> {new_mode})" if status == "M" and old_mode != new_mode else ""
        files.append(f"{status} {os.fsdecode(path)}{note}" + (" (binary)" if path in binaries else ""))
    target = task_dir(root, ident) / "review.patch"
    write(target, patch)
    short = git(root, "rev-parse", "--short", fork).strip().decode("ascii")
    newline = b"\n"
    print(target)
    print(f"Base: {name} ({short})")
    if not files:
        print(f"No changes against {name}")
    for line in files:
        print(line)
    print(f"Size: {len(patch)} bytes, {patch.count(newline)} lines")
    if binaries and not args.binary:
        print("Binary files are listed but their content is not in the patch; rerun with --binary to replay them")
    print("Untracked, not included:" + ("" if left else " none"))
    for path in left:
        print(f"  {path}")


def verify(root, args):
    if args.task is CURRENT:
        args.task = current_task(root)
    evidence_path = None
    if args.task:
        read_task(root, args.task)
        require_task_branch(root, args.task)
        evidence_path = task_dir(root, args.task) / "evidence.json"
        record = {"task": args.task, "engine": VERSION, "passed": False}
        write_json(evidence_path, record)
        before = fingerprint(root, args.task)
    results = {}
    configured = checks(root)
    interval = heartbeat_seconds(read_json(project_path(root, CONFIG)))

    def progress(value):
        if evidence_path is not None:
            record["progress"] = value
            write_json(evidence_path, record)

    def stop(signum, _frame):
        # Raise once so run_check stops the check's process group; ignore repeats while it does.
        for sig in stops:
            signal.signal(sig, signal.SIG_IGN)
        raise SystemExit(128 + signum)

    stops = [sig for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGHUP", None)) if sig is not None]
    previous = {sig: signal.signal(sig, stop) for sig in stops}
    try:
        for name, argv, timeout in configured:
            print(f"[{name}] {argv!r}", flush=True)
            code = run_check(root, name, argv, timeout, interval, progress)
            results[name] = code
            print(f"[{name}] {'PASS' if code == 0 else f'FAIL ({code})'}", flush=True)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if evidence_path is not None and record.pop("progress", None) is not None:
            write_json(evidence_path, record)
    passed = all(code == 0 for code in results.values())
    if evidence_path is not None:
        if before != fingerprint(root, args.task):
            print("Project inputs changed during verification; rerun on a stable snapshot.", file=sys.stderr)
            passed = False
        record.update(passed=passed, fingerprint=before, checks=results)
        write_json(evidence_path, record)
        print(evidence_path)
    return 0 if passed else 1


def utc_iso(wall):
    return datetime.datetime.fromtimestamp(wall, datetime.timezone.utc).isoformat(timespec="seconds")


def load_note():
    """", load 14.2 on 8 CPUs", or "" where the load average is unavailable."""
    try:
        load = os.getloadavg()[0]
    except (AttributeError, OSError):
        return ""
    return f", load {load:.1f} on {os.cpu_count() or '?'} CPUs"


def forward(source, target, seen):
    """Copy a check's output as it arrives, partial lines included, noting when it last printed."""
    sink = getattr(target, "buffer", None)
    fd = source.fileno()
    broken = False
    while True:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        seen[0] = time.monotonic()
        if broken:
            continue  # Our own output is gone; keep draining so the check doesn't block on a full pipe.
        try:
            if sink is None:
                target.write(chunk.decode(errors="replace"))
            else:
                sink.write(chunk)
            target.flush()
        except (OSError, ValueError):
            broken = True
    source.close()


def stop_group(proc, grouped):
    """Stop the check and, where process groups exist, everything it started."""
    def signal_all(sig):
        try:
            if grouped:
                os.killpg(proc.pid, sig)
            elif sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()
        except OSError:
            pass
    signal_all(signal.SIGTERM)
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    signal_all(getattr(signal, "SIGKILL", signal.SIGTERM))
    proc.wait()


def run_check(root, name, argv, timeout, interval, progress):
    """Run one check, reporting every interval while it runs; return its exit code (124 on timeout)."""
    grouped = hasattr(os, "setsid") and hasattr(os, "killpg")
    env = dict(os.environ)
    # Pipes make Python block-buffer stdout, which hides output and overstates quiet time; users can override.
    env.setdefault("PYTHONUNBUFFERED", "1")
    try:
        proc = subprocess.Popen(argv, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=grouped, env=env)
    except OSError as error:
        print(f"[{name}] {error}", file=sys.stderr)
        return 126
    start, start_wall = time.monotonic(), time.time()
    seen = [None]
    readers = [threading.Thread(target=forward, args=(pipe, target, seen), daemon=True)
               for pipe, target in ((proc.stdout, sys.stdout), (proc.stderr, sys.stderr))]
    for reader in readers:
        reader.start()

    def status():
        now = time.monotonic()
        quiet = now - (seen[0] if seen[0] is not None else start)
        return now, f"{now - start:.0f}s elapsed, quiet {quiet:.0f}s{load_note()}"

    def report(now):
        wall = time.time()
        progress({"check": name, "heartbeat_seconds": interval, "started": utc_iso(start_wall),
                  "last_output": None if seen[0] is None else utc_iso(wall - (now - seen[0])),
                  "last_progress": utc_iso(wall)})

    deadline, beat = start + timeout, start + interval
    try:
        report(start)
        while True:
            try:
                code = proc.wait(timeout=max(min(deadline, beat) - time.monotonic(), 0))
                break
            except subprocess.TimeoutExpired:
                now, detail = status()
                if now >= deadline:
                    stop_group(proc, grouped)
                    print(f"[{name}] timed out after {timeout}s: {detail}", file=sys.stderr, flush=True)
                    code = 124
                    break
                if now >= beat:
                    print(f"[{name}] still running: {detail}", file=sys.stderr, flush=True)
                    report(now)
                    while beat <= now:
                        beat += interval
    except BaseException:
        stop_group(proc, grouped)
        raise
    for reader in readers:
        # A process the check left behind may hold the pipes open; don't wait on it.
        reader.join(timeout=1)
    return code


def worktree_path(root, ident):
    primary = primary_checkout(root)
    return project_path(primary.parent, f"{primary.name}.worktrees/{ident}")


def run_quiet(root, *argv, env=None):
    try:
        out = subprocess.run(argv, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
                             stdin=subprocess.DEVNULL, env={**os.environ, **env} if env else None)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return os.fsdecode(out.stdout).strip() if out.returncode == 0 else None


def branch_name(root, ident):
    config = project_path(root, CONFIG)
    pattern = read_json(config).get("branch", DEFAULT_BRANCH) if config.exists() else DEFAULT_BRANCH
    if not isinstance(pattern, str) or "{id}" not in pattern:
        raise HarnessError(f"{CONFIG}: branch must be a pattern containing {{id}}")
    user = ""
    if "{user}" in pattern:
        user = run_quiet(root, "git", "config", "harness.user") or (
            shutil.which("gh") and run_quiet(root, "gh", "api", "user", "--jq", ".login"))
        if not user:
            raise HarnessError("Set your branch owner once: git config --global harness.user <github-login>")
    try:
        return pattern.format(user=user, id=ident)
    except (KeyError, IndexError, ValueError) as error:
        raise HarnessError(f"{CONFIG}: branch pattern supports only {{user}} and {{id}}") from error


def worktree_new(root, args):
    if args.base is None and git(root, "status", "--porcelain", "--untracked-files=normal"):
        raise HarnessError("Commit or stash pending changes, or choose an explicit --base")
    path = worktree_path(root, args.id)
    if path.exists():
        raise HarnessError(f"Worktree path already exists: {path}")
    branch = args.branch or branch_name(root, args.id)
    git(root, "check-ref-format", "--branch", branch)
    base = git(root, "rev-parse", "--verify", "--end-of-options", (args.base or "HEAD") + "^{commit}")
    git(root, "worktree", "add", "-b", branch, str(path), base.strip().decode("ascii"))
    head = default_branch(root)
    if args.base and head and run_quiet(root, "git", "merge-base", "--is-ancestor", base.strip().decode("ascii"), head) is None:
        print(f"Warning: {args.base} is not merged into {head}. A pull request to {head} will include its changes; "
              f"record --base {args.base} on the task to stack the pull request instead.", file=sys.stderr)
    print(path)


def worktree_list(root, _args):
    sys.stdout.buffer.write(git(root, "worktree", "list"))


def worktree_remove(root, args):
    path = worktree_path(root, args.id)
    if root == path:
        raise HarnessError("Run worktree remove from a different checkout")
    if not path.is_dir() or os.fsdecode(git(path, "rev-parse", "--show-toplevel").rstrip(b"\n")) != str(path):
        raise HarnessError(f"No task worktree at {path}")
    branch = current_branch(path)
    status = None
    if (task_dir(root, args.id) / "task.json").exists():
        require_task_branch(path, args.id)
        status = read_task(root, args.id)["status"]
    git(root, "worktree", "remove", str(path))
    print(f"Removed {path}")
    if status in FINISHED:
        retire(root, args.id, branch, args.keep_record, args.keep_branch)
    else:
        print(f"Kept branch {branch} and any task state")


FINISHED = ("merged", "abandoned")


def retire(root, ident, branch, keep_record=False, keep_branch=False):
    """Delete a finished task's local branch and state; its committed documents stay in Git."""
    if branch and not keep_branch and run_quiet(root, "git", "rev-parse", "--verify", "--quiet",
                                                f"refs/heads/{branch}") is not None:
        git(root, "branch", "-D", "--", branch)
        print(f"Deleted local branch {branch}")
    if not keep_record and task_dir(root, ident).exists():
        shutil.rmtree(task_dir(root, ident))
        print(f"Deleted task state {ident}")


def owns_worktree(root, path, branch):
    """Whether path is a worktree of this repository, at its own top level, on branch; never raises."""
    listed = run_quiet(root, "git", "worktree", "list", "--porcelain")
    worktrees = {Path(line[len("worktree "):]).resolve() for line in (listed or "").splitlines()
                 if line.startswith("worktree ")}
    top = run_quiet(path, "git", "rev-parse", "--show-toplevel")
    return (bool(branch) and path.resolve() in worktrees and top is not None and Path(top).resolve() == path.resolve()
            and run_quiet(path, "git", "symbolic-ref", "--quiet", "--short", "HEAD") == branch)


def worktree_clean(root, args):
    """Remove worktrees, local branches, and state of every merged or abandoned task."""
    run_quiet(root, "git", "fetch", "--prune", "--quiet", "origin")
    folder = project_path(primary_checkout(root), STATE)
    finished = [path.parent.name for path in sorted(folder.glob("*/task.json"))
                if json.loads(path.read_text(encoding="utf-8")).get("status") in FINISHED] if folder.is_dir() else []
    if not finished:
        print("No merged or abandoned tasks to clean up")
    for ident in finished:
        task = read_task(root, ident)
        path = worktree_path(root, ident)
        if path.is_dir():
            if path == root:
                print(f"Skipped {ident}: it is the current checkout")
                continue
            if not owns_worktree(root, path, task.get("branch")):
                print(f"Skipped {ident}: {path} is not the task worktree on {task.get('branch')}")
                continue
            if git(path, "status", "--porcelain", "--untracked-files=normal"):
                print(f"Skipped {ident}: {path} has uncommitted changes")
                continue
            git(root, "worktree", "remove", str(path))
            print(f"Removed {path}")
        retire(root, ident, task.get("branch"), args.keep_record, args.keep_branch)


def feedback_new(root, args):
    path = project_path(root, f"feedback/pending/{args.id}.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        file.write(f"# {args.title}\n\n## Friction observed\n\n## Reusable improvement\n\n## How to verify it\n")
    print(path.relative_to(root))


def feedback_list(root, _args):
    for path in sorted(project_path(root, "feedback/pending").glob("*.md")):
        print(path.relative_to(root))


UAT_DOC = "docs/UAT.md"
STARTERS = {
    "docs/ARCHITECTURE.md": "# Architecture\n\nDescribe the system, entry points, and boundaries here.\n",
    "docs/adr/README.md": "# Decisions\n\nRecord durable decisions and their trade-offs here.\n",
    UAT_DOC: """# User acceptance

No scenarios yet; acceptance is recorded as skipped
(`task uat skipped --reason "no scenarios in docs/UAT.md"`).

After a clean review, a separate acceptance role uses this document to prove a task's acceptance
criteria the way a user would, on the committed snapshot and without changing product code or tests.
Grow it with the product: start with one scenario for the main user-visible capability, and remove
the "No scenarios yet" line above when you add it.

## How to run the product as a user

Write the exact commands to build, install, or start the product from a fresh task worktree, and how
a user reaches it (an import, a command, a URL, a screen).

## Scenarios

Write each scenario as given / when / then, with exact commands and the observations that count as a
pass:

    ### <capability>
    - Given: <starting state and data>
    - When: <exact command or user action>
    - Then: <what the user observes: output, response, screen>

Examples by project type:

- Library: run the documented examples or doctests against the built package.
- CLI: invoke the command with sample inputs and compare its output and exit code with the expected ones.
- Service: start it locally, call its endpoints, and check the responses and status codes.
- UI: drive the interface through the user's path, capture screenshots, and check accessibility.

## Evidence to capture

Name what the acceptance role keeps as proof: logs, command output, responses, or screenshots. It
writes them under the ignored `.harness/state/<id>/uat/` folder and summarizes them in the task's
`HANDOFF.md` under `## User acceptance`.

## Isolation

Several task worktrees can run at once. Say how a scenario avoids clashes: ports, databases, data
directories, and caches per worktree, and how to clean them up.

## Growing this document

Add a scenario when a user-visible capability ships. When a scenario is stable and cheap to run,
promote it into an automated check in `harness.json` so `verify` runs it on every task, and keep
here only what needs a user's eye.
""",
}


def legacy_records(root):
    """Task folders that engine 0.1.0 committed under tasks/<id>/."""
    tracked = set(os.fsdecode(name) for name in git(root, "ls-files", "-z", "--", "tasks").split(b"\0") if name)
    return sorted({name.split("/")[1] for name in tracked
                   if re.fullmatch(r"tasks/[^/]+/task\.json", name)
                   and f"tasks/{name.split('/')[1]}/HANDOFF.md" in tracked})


def default_branch(root):
    head = run_quiet(root, "git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return head if head and head.startswith("origin/") else None


def vendored_version(path):
    match = re.search(rb'^VERSION = "([^"]+)"$', path.read_bytes(), re.MULTILINE)
    return match[1].decode() if match else "unknown"


def doctor(root, _args):
    """Report each setup item; exit 1 if anything is missing or broken. Never writes."""
    print(f"Harness {VERSION} in {root}")
    failed = False

    def report(item, detail, state, ok=True):
        nonlocal failed
        failed |= not ok
        print(f"[{item}] {detail}: {state}")

    outdated = False
    engine = None if SOURCE == root / "engine/harness.py" else project_path(root, ENGINE)
    if engine is None:
        report("engine", "engine/harness.py", f"source {VERSION}")
    elif not engine.is_file():
        report("engine", ENGINE, "missing; run init", ok=False)
    else:
        found = vendored_version(engine)
        outdated = found != VERSION
        report("engine", ENGINE, found if found == VERSION
               else f"{found}, outdated; upgrade to {VERSION} when no task is in flight")
    configured = []
    try:
        configured = checks(root)
        report("config", CONFIG, f"{len(configured)} check(s)")
    except HarnessError as error:
        report("config", CONFIG, f"invalid or missing ({error})", ok=False)
    try:
        settings = project_version_config(root)
        if settings is None:
            report("version", f"{CONFIG} version", 'not configured; configure it to gate version bumps, '
                   'or set "version": false to opt out')
        elif settings is False:
            report("version", f"{CONFIG} version", "opted out")
        else:
            found = []
            for path, regex in settings["files"]:
                try:
                    found.append((path, regex, project_path(root, path).read_bytes().decode("utf-8")))
                except (OSError, UnicodeError):
                    found.append((path, regex, None))
            current = single_version(found, "in the working tree")
            report("version", ", ".join(path for path, _ in settings["files"]), f"{current} ({settings['scheme']})")
    except HarnessError as error:
        report("version", f"{CONFIG} version", f"invalid ({error})", ok=False)
    if SOURCE != root / "engine/harness.py":
        agents = project_path(root, "AGENTS.md")
        try:
            text = agents.read_bytes().decode("utf-8") if agents.exists() else ""
            if BEGIN not in text:
                report("agents", "AGENTS.md managed block", "missing; run init", ok=False)
            else:
                current = managed_agents(agents) == text
                report("agents", "AGENTS.md managed block", "current" if current else "outdated; upgrade refreshes it")
        except (HarnessError, UnicodeError) as error:
            report("agents", "AGENTS.md managed block", str(error), ok=False)
        ignore = project_path(root, ".harness/.gitignore")
        ignored = ignore.is_file() and "state/" in ignore.read_text().split()
        report("records", ".harness/.gitignore", "ignores state/" if ignored
               else "missing; upgrade adds it" if outdated else "missing; run init", ok=ignored or outdated)
        tracked = [os.fsdecode(name) for name in git(root, "ls-files", "-z", "--", ".harness").split(b"\0")
                   if name and os.fsdecode(name).rsplit("/", 1)[-1] in ("task.json", "evidence.json")]
        report("records", "tracked task state", "none" if not tracked else
               f"{', '.join(tracked)}; remove with git rm --cached", ok=not tracked)
        for name in STARTERS:
            present = project_path(root, name).is_file()
            # Engines before 0.8.0 didn't write docs/UAT.md; upgrade adds it.
            advisory = name == UAT_DOC and outdated
            report("docs", name, "present" if present else "missing; upgrade adds it" if advisory
                   else "missing; run init", ok=present or advisory)
    if SOURCE != root / "engine/harness.py":
        legacy = legacy_records(root)
        report("legacy", "committed task records", "none" if not legacy else
               f"{', '.join('tasks/' + name for name in legacy)}; remove them in the upgrade pull request",
               ok=not legacy or outdated)
    for name, argv, _ in configured:
        executable = argv[0]
        if os.path.dirname(executable):
            path = root / executable
            available = path.is_file() and os.access(path, os.X_OK)
        else:
            available = shutil.which(executable) is not None
        report(name, executable, "available" if available else "missing", ok=available)
    protected, detail = branch_protection(root)
    report("protection", detail, {True: "protected", False: "NOT protected", None: "not checked"}[protected],
           ok=protected is not False)
    target = github_target(root)
    if target:
        repo, branch = target
        email = run_quiet(root, "git", "config", "user.email") or ""
        if not email:
            report("identity", "git user.email", "missing; set it before committing", ok=False)
        else:
            noreply = email.endswith("@users.noreply.github.com")
            report("identity", f"git user.email {email}", "GitHub no-reply" if noreply else
                   "not a GitHub no-reply address; GitHub rejects pushes (GH007) if email privacy blocks it")
        reachable = run_quiet(root, "git", "-c", "core.askPass=true", "ls-remote", "--exit-code", "origin", "HEAD",
                              env={"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": (run_quiet(root, "git", "config", "core.sshCommand") or "ssh")
                                   + " -o BatchMode=yes"})
        can_push = shutil.which("gh") and run_quiet(root, "gh", "api", f"repos/{repo}", "--jq", ".permissions.push")
        if reachable is None:
            report("push", "origin", "unreachable; unlock your key (ssh-add) or check credentials", ok=False)
        else:
            report("push", "origin", {"true": "authenticated, write access", "false": "authenticated, NO write access"}
                   .get(can_push, "authenticated"), ok=can_push != "false")
        rules = run_quiet(root, "gh", "api", f"repos/{repo}/rules/branches/{branch}", "--jq", "[.[].type] | join(\",\")") \
            if shutil.which("gh") else None
        legacy_checks = run_quiet(root, "gh", "api", f"repos/{repo}/branches/{branch}/protection/required_status_checks",
                                  "--jq", ".contexts | length") if shutil.which("gh") else None
        settings = run_quiet(root, "gh", "api", f"repos/{repo}", "--jq",
                             '"\\(.squash_merge_commit_title)/\\(.squash_merge_commit_message) '
                             '\\(.delete_branch_on_merge) \\(.allow_auto_merge)"') if shutil.which("gh") else None
        if settings:
            squash, delete_branch, auto_merge = settings.split()
            report("merge", "squash commit", "PR title and description" if squash == "PR_TITLE/PR_BODY" else
                   f"{squash}; set PR_TITLE/PR_BODY so merge commits keep the PR's decisions")
            report("merge", "delete branch on merge", "on" if delete_branch == "true" else
                   "off; merged branches pile up on GitHub")
            report("merge", "auto-merge", "allowed" if auto_merge == "true" else
                   "off; merging when checks pass needs the session to wait")
        if rules is not None or legacy_checks is not None:
            required = "required_status_checks" in (rules or "").split(",") or legacy_checks not in (None, "0")
            workflows = [path.name for path in root.glob(".github/workflows/*.y*ml")]
            report("ci", f"{repo} {branch}", "required status checks" if required else
                   "no required status checks; workflows run but don't gate merges, so auto-merge won't wait for them"
                   if workflows else "no required status checks; merges rely on local checks only")
    return 1 if failed else 0


def github_target(root):
    """Return (owner/repo, default branch) for a GitHub origin, or None."""
    url = run_quiet(root, "git", "config", "--get", "remote.origin.url")
    match = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url or "")
    if not match:
        return None
    repo = f"{match[1]}/{match[2]}"
    head = default_branch(root)
    branch = head.split("/", 1)[1] if head else shutil.which("gh") and run_quiet(
        root, "gh", "repo", "view", repo, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name")
    return (repo, branch) if branch else None


def branch_protection(root):
    """Return (True|False|None, detail) for the GitHub default branch of origin."""
    url = run_quiet(root, "git", "config", "--get", "remote.origin.url")
    match = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url or "")
    if not match:
        return None, "origin is not a GitHub repository"
    repo = f"{match[1]}/{match[2]}"
    if not shutil.which("gh"):
        return None, f"{repo} (install gh to check)"
    head = run_quiet(root, "git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    branch = head.split("/", 1)[1] if head and "/" in head else run_quiet(
        root, "gh", "repo", "view", repo, "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name")
    if not branch:
        return None, f"{repo} (default branch unknown)"
    legacy = run_quiet(root, "gh", "api", f"repos/{repo}/branches/{branch}", "--jq", ".protected")
    rules = run_quiet(root, "gh", "api", f"repos/{repo}/rules/branches/{branch}", "--jq", "length")
    if legacy == "true" or rules not in (None, "0"):
        return True, f"{repo} {branch}"
    if legacy == "false" and rules == "0":
        return False, f"{repo} {branch}"
    if legacy is None and rules is None:
        return None, f"{repo} {branch} (GitHub API unavailable)"
    return None, f"{repo} {branch} (rules unreadable; private repos need a paid plan for protection)"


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
    command(commands, "verify", verify, "run project checks").add_argument(
        "--task", type=slug, nargs="?", const=CURRENT, help="record evidence for a task (default: the current task branch)")
    version = command(commands, "version", version_command, "print the engine version, or check the project's bump")
    version.set_defaults(action=None)
    check = version.add_subparsers(dest="action").add_parser(
        "check", help="check that changes since the base have exactly one version step (exit 1 if not)")
    check.add_argument("--base", help="ref to compare with (default: the current task's base, else the default branch)")

    tasks = commands.add_parser("task", help="manage task records").add_subparsers(required=True)
    new = command(tasks, "new", task_new, "create a task record", ident=True)
    new.add_argument("--title", required=True)
    new.add_argument("--track", choices=("small", "feature"), default="small")
    new.add_argument("--base", help="branch the pull request targets (default: the repository default)")
    new.add_argument("--time-budget", type=budget_value, default=KEEP, metavar="MINUTES",
                     help=f"advisory time budget in minutes, or {UNLIMITED} (default: {UNLIMITED})")
    new.add_argument("--token-budget", type=budget_value, default=KEEP, metavar="N",
                     help=f"advisory token budget, or {UNLIMITED} (default: {UNLIMITED})")
    command(tasks, "list", task_list, "list task records")
    command(tasks, "show", task_show, "show task metadata and paths (default: the current task branch)").add_argument(
        "id", type=slug, nargs="?")
    status = command(tasks, "status", task_status, "move a task to its next status: [id] status")
    status.add_argument("id", metavar="[id]")
    status.add_argument("status", nargs="?", help=f"one of {', '.join(NEXT_STATUS)}")
    approve = command(tasks, "approve", task_approve,
                      "record the user's approval of a high-risk category in the task's BRIEF.md")
    approve.add_argument("category", help=f"one of {', '.join(CATEGORIES)}")
    approve.add_argument("--by", required=True, help="who approved, as the user stated it")
    approve.add_argument("--note", help="the user's words or context")
    approve.add_argument("--task", type=slug, help="task id (default: the current task branch)")
    budget = command(tasks, "budget", task_budget,
                     "set a task's advisory budget in task.json and its BRIEF.md; never blocks")
    budget.add_argument("id", type=slug, nargs="?", help="task id (default: the current task branch)")
    budget.add_argument("--time", type=budget_value, default=KEEP, metavar="MINUTES",
                        help=f"minutes, or {UNLIMITED} (default: keep)")
    budget.add_argument("--tokens", type=budget_value, default=KEEP, metavar="N",
                        help=f"tokens, or {UNLIMITED} (default: keep)")
    uat = command(tasks, "uat", task_uat, "record the acceptance result of a task in in-uat")
    uat.add_argument("outcome", choices=UAT_OUTCOMES)
    uat.add_argument("--reason", help="why it failed or was skipped (required for failed and skipped)")
    uat.add_argument("--task", type=slug, help="task id (default: the current task branch)")

    review = commands.add_parser("review", help="prepare an independent review").add_subparsers(required=True)
    patch = command(review, "patch", review_patch,
                    f"write the task's change against its base to {STATE}/<id>/review.patch; never blocks")
    patch.add_argument("--task", type=slug, help="task id (default: the current task branch)")
    patch.add_argument("--base", help="ref to compare with (default: the task's base, else the default branch)")
    patch.add_argument("--include", action="append", default=[], metavar="PATH",
                       help="an untracked file or directory that belongs to the change (repeatable)")
    patch.add_argument("--binary", action="store_true", help="carry binary content so the patch replays it")

    trees = commands.add_parser("worktree", help="manage isolated task checkouts").add_subparsers(required=True)
    tree = command(trees, "new", worktree_new, "create a worktree and task branch", ident=True)
    tree.add_argument("--base", help="commit to start from (default: HEAD)")
    tree.add_argument("--branch", help=f"branch name (default: harness.json branch pattern, else {DEFAULT_BRANCH})")
    command(trees, "list", worktree_list, "list Git worktrees")
    remove = command(trees, "remove", worktree_remove, "remove a clean task worktree", ident=True)
    clean = command(trees, "clean", worktree_clean, "remove worktrees, branches, and state of all finished tasks")
    for sub in (remove, clean):
        sub.add_argument("--keep-record", action="store_true", help="keep finished tasks' local state")
        sub.add_argument("--keep-branch", action="store_true", help="keep finished tasks' local branches")

    feedback = commands.add_parser("feedback", help="record reusable workflow improvements").add_subparsers(required=True)
    command(feedback, "new", feedback_new, "record feedback locally", ident=True).add_argument("--title", required=True)
    command(feedback, "list", feedback_list, "list pending feedback")
    return cli


def main():
    args = parser().parse_args()
    try:
        return args.handler(None if args.command == "version" and args.action is None else repo_root(), args) or 0
    except (HarnessError, OSError, UnicodeError) as error:
        print(f"harness: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
