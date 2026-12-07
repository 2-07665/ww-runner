"""Command line: ``python wwrun.py <command>``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import checks, run as run_mod, settings as settings_mod, setup_cmd
from .runlog import RunLog
from .settings import Settings, SettingsError
from .status import read_status


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except SettingsError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ww_runner", description="Run ok-ww tasks for AUTO-MAS.")
    parser.add_argument("--settings", help="path to settings.toml (default: next to this project)")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("stamina", help="read stamina and daily points (read-only)")
    p.add_argument("--account", help="account name; default: all accounts")
    p.set_defaults(handler=cmd_stamina)

    p = commands.add_parser("check", help="verify the whole setup (live, read-only)")
    p.set_defaults(handler=cmd_check)

    p = commands.add_parser("run", help="run one task for one account (what AUTO-MAS calls)")
    p.add_argument("mode", choices=("daily", "stamina", "weekly"))
    p.add_argument("--account", help="account name, for runs by hand; default: the one AUTO-MAS put in automas.ini")
    p.add_argument("--dry-run", action="store_true", help="decide and print; start and write nothing")
    p.add_argument("--force", action="store_true", help="run even if the Sheet or the decision says skip")
    p.set_defaults(handler=cmd_run)

    p = commands.add_parser("setup", help="create settings.toml (asks a few questions)")
    p.add_argument("--force", action="store_true", help="replace an existing settings.toml")
    p.set_defaults(handler=cmd_setup)
    return parser


ACCOUNT_FILE = "automas.ini"
ACCOUNT_FILE_TEXT = (
    "; AUTO-MAS asks every General script for a \"config file\". Point its ConfigPath at this file.\n"
    "; One script can serve several accounts: give each AUTO-MAS user a copy of this file with one\n"
    "; more line, for example:  account = cn\n"
    "; AUTO-MAS copies that file here before the user's run. ww-runner reads the line and removes it.\n"
)


def take_account(path: Path, keep: bool = False) -> str | None:
    """The account name AUTO-MAS left in the file. The line is removed, so it cannot be used twice."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().lower() == "account" and value.strip():
            if not keep:
                path.write_text(ACCOUNT_FILE_TEXT, encoding="utf-8", newline="\n")
            return value.strip()
    return None


def cmd_run(args: argparse.Namespace) -> int:
    settings = settings_mod.load(args.settings)
    if args.account:
        account, name = settings.account(args.account), f"{args.account}-{args.mode}"
    else:  # one AUTO-MAS script for several accounts: one log, the account comes from the file
        name = args.mode
        chosen = take_account(settings.path.parent / ACCOUNT_FILE, keep=args.dry_run)
        try:
            if chosen is None:
                raise SettingsError(f"no --account, and no 'account = ...' line in {ACCOUNT_FILE}")
            account = settings.account(chosen)
        except SettingsError as exc:
            if args.dry_run:
                raise
            return RunLog(settings.log_dir / f"{name}.log").finish(False, str(exc))
    path = None if args.dry_run else settings.log_dir / f"{name}.log"
    log = RunLog(path)
    try:
        return run_mod.run(settings, account, args.mode, log, dry_run=args.dry_run, force=args.force)
    except BaseException as exc:  # the final line must be written whatever happens
        if log.finished:
            raise
        code = log.finish(False, f"internal error: {type(exc).__name__}: {exc}")
        if isinstance(exc, Exception):
            return code
        raise


def cmd_stamina(args: argparse.Namespace) -> int:
    settings = settings_mod.load(args.settings)
    accounts = [settings.account(args.account)] if args.account else list(settings.accounts.values())
    failed = False
    for account in accounts:
        try:
            status, notes = read_status(account)
        except Exception as exc:
            failed = True
            print(f"{account.name}: ERROR {exc}")
            continue
        print(f"{account.name}: stamina {status.stamina}+{status.backup}, daily points {status.daily_points}, "
              f"via {status.source} ({status.region})" + "".join(f"\n  note: {note}" for note in notes))
    return 1 if failed else 0


def cmd_check(args: argparse.Namespace) -> int:
    settings: Settings = settings_mod.load(args.settings)
    print(f"settings: {settings.path}")
    worst = checks.OK
    for level, item, detail in checks.run_checks(settings):
        print(f"{level} {item}: {detail}")
        if level == checks.FAIL or (level == checks.WARN and worst == checks.OK):
            worst = level
    print({checks.OK: "All good.", checks.WARN: "Usable, with warnings.", checks.FAIL: "Not ready: fix the FAIL lines."}[worst])
    return 1 if worst == checks.FAIL else 0


def cmd_setup(args: argparse.Namespace) -> int:
    target = settings_mod.settings_path(args.settings)
    if target.exists() and not args.force:
        print(f"{target} already exists. Use --force to replace it.", file=sys.stderr)
        return 2
    try:
        text = setup_cmd.interactive(target.parent)
    except (ValueError, OSError, EOFError) as exc:
        print(f"Setup stopped: {exc}", file=sys.stderr)
        return 2
    target.write_text(text, encoding="utf-8")
    print(f"wrote {target}")
    for name in setup_cmd.create_log_files(target.parent / "logs"):
        print(f"created logs/{name} (AUTO-MAS wants the log file to exist)")
    print("Next: python wwrun.py check")
    return 0
