#!/usr/bin/env python3
"""Reproduce OpenManager's placeholder substitution for a plugin action.

Usage:
    python3 tools/simulate_command.py plugins/<folder>/manifest.json <action-id>
        --path /data/local/tmp/omtest/app.apk
        [--settings key=value ...]

Prints the final command OpenManager would run in its terminal:
buildSafeCommand in OmPackageSecurity.kt quotes {path}, {dir}, {name}, {stem},
{ext} and {setting.*} with POSIX single quotes automatically, and {name} /
{stem} get a "./" prefix when they start with a dash.
"""

import argparse
import json
from pathlib import Path


def shell_quote(value):
    return "'" + value.replace("'", "'\\''") + "'"


def not_an_option(name):
    return "./" + name if name.startswith("-") else name


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("manifest")
    ap.add_argument("action_id")
    ap.add_argument("--path", default="/data/local/tmp/omtest/app.apk")
    ap.add_argument("--settings", nargs="*", default=[])
    ap.add_argument("--print-cwd", action="store_true",
                    help="print only the working directory OpenManager would use")
    args = ap.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    action = next(a for a in manifest["actions"] if a["id"] == args.action_id)
    runner = action["runner"]
    if runner["kind"] != "terminal_command":
        raise SystemExit(f"action {args.action_id} uses {runner['kind']}, "
                         "only terminal_command actions can be simulated here")

    path = args.path.replace("\\", "/")
    if action["type"] == "folder_action":
        directory = path.rstrip("/") or "/"
    else:
        directory = path.rsplit("/", 1)[0] if "/" in path else "/"
    if args.print_cwd:
        print(directory)
        return
    name = path.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    stem = name[:dot] if dot > 0 else name
    ext = name[dot + 1:] if dot > 0 else ""

    values = {
        "path": path,
        "dir": directory,
        "name": not_an_option(name),
        "stem": not_an_option(stem),
        "ext": ext,
    }
    for pair in args.settings:
        key, _, value = pair.partition("=")
        values["setting." + key] = value

    out = runner["commandTemplate"]
    for key in sorted(values, key=len, reverse=True):
        out = out.replace("{" + key + "}", shell_quote(values[key]))
    print(out)


if __name__ == "__main__":
    main()
