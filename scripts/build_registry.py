#!/usr/bin/env python3
"""Validate, package and index every plugin in this repository.

Usage:
    python3 scripts/build_registry.py           # build dist/ and registry.json
    python3 scripts/build_registry.py --check   # verify they are up to date

Only the Python standard library is needed. The rules mirror the app itself
(OmPackageSecurity.validatePluginManifest in OpenManager), so a package that
passes here installs in OpenManager.
"""

import argparse
import hashlib
import io
import json
import re
import struct
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
REGISTRY = ROOT / "registry.json"

HOMEPAGE = "https://github.com/anhot11/OMREA-Plugins"
RAW_BASE = "https://raw.githubusercontent.com/anhot11/OMREA-Plugins/main/"
DOWNLOAD_BASE = RAW_BASE + "dist/"
SCHEMA_VERSION = 1
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
# icon.png is shown bigger in the store: up to 54 dp, 216 px on the densest phones.
ICON_SIZES = range(96, 513)

# Patterns of the app (OmPackageSecurity).
ID_RE = re.compile(r"[a-z0-9._-]{3,80}")
VERSION_RE = re.compile(r"[0-9A-Za-z.+_-]{1,40}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
SLUG_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
ACTION_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,80}")
EXTENSION_RE = re.compile(r"(?:[a-z0-9_+-]{1,16}|\*)")
ICON_NAME_RE = re.compile(r"[a-z0-9_-]{0,40}")
SETTING_KEY_RE = re.compile(r"[a-z0-9_]{1,40}")
LANG_RE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?")
PLACEHOLDER_RE = re.compile(r"\{(path|dir|name|stem|ext|setting\.[a-z0-9_]{1,40})\}")
URL_PLACEHOLDER_RE = re.compile(r"\{[a-z]{1,20}\}")

PERMISSIONS = {"terminal.exec", "file.read", "editor.selection", "network.https", "clipboard.write"}
ACTION_TYPES = {"file_action", "editor_selection", "folder_action"}
RUNNER_KINDS = {"terminal_command", "http_translate", "copy_transformed", "open_url"}
TRANSFORMS = {"uppercase", "lowercase", "trim", "base64_encode", "base64_decode",
              "url_encode", "url_decode", "sha256"}
SETTING_TYPES = {"string", "bool", "select", "int", "folder"}
LOCAL_URL_SUFFIXES = {"localhost", "local", "localdomain", "internal", "intranet",
                      "lan", "home", "corp", "private"}

COMMON_KEYS = {"format", "schemaVersion", "id", "name", "version", "author",
               "description", "permissions", "actions"}
OPTIONAL_PLUGIN_KEYS = {"category", "icon", "screenshots", "settings", "tool",
                        "translations", "minVersionCode", "credit"}


class ManifestError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ManifestError(message)


def matches(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def has_control_chars(value):
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def check_keys(obj, expected, where, optional=frozenset()):
    require(isinstance(obj, dict), f"{where} must be an object")
    missing = expected - obj.keys()
    unknown = obj.keys() - expected - optional
    require(not missing, f"{where}: missing {sorted(missing)}")
    require(not unknown, f"{where}: unknown {sorted(unknown)}")


def is_safe_https_url(url):
    """The app's isSafeHttpsUrl, simplified: the app checks it again on install."""
    if not isinstance(url, str) or len(url) > 8000:
        return False
    if any(c <= " " or c > "~" or c == "\\" for c in url):
        return False
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc:
        return False
    host = parts.hostname.lower().rstrip(".")
    labels = host.split(".")
    if len(labels) < 2 or any(not label for label in labels):
        return False
    if labels[-1] in LOCAL_URL_SUFFIXES or host.endswith(".home.arpa"):
        return False
    return True


def check_command_template(template):
    """Port of OmPackageSecurity.validateCommandTemplate."""
    require(isinstance(template, str), "commandTemplate must be a string")
    require(template.strip() and len(template) <= 2000,
            "commandTemplate must be non-blank and <= 2000 chars")
    require(not has_control_chars(template), "commandTemplate has control characters")
    for form in ("$'", "((", "<<"):
        require(form not in template, f"commandTemplate cannot use {form!r}")
    placeholders = {m.start() for m in PLACEHOLDER_RE.finditer(template)}
    quote = None
    i = 0
    n = len(template)
    while i < n:
        c = template[i]
        if i in placeholders and quote is not None:
            raise ManifestError("commandTemplate has a placeholder inside quotes; "
                                "it is quoted automatically")
        if c == "\\" and quote != "'":
            if i + 1 in placeholders:
                raise ManifestError("commandTemplate escapes a placeholder")
            i += 2
            continue
        if quote is not None:
            if c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        i += 1
    require(quote is None, "commandTemplate has an unclosed quote")


def check_cwd(cwd):
    """Port of OmPackageSecurity.isValidWorkingDirectory."""
    if cwd is None:
        return
    require(isinstance(cwd, str) and cwd, "cwd must be a non-empty string")
    rest = cwd[5:] if cwd.startswith("{dir}") else cwd
    require(rest.startswith("/") or (rest == "" and cwd != ""), "cwd must be absolute or {dir}...")
    require(len(cwd) <= 500, "cwd is too long")
    require("{" not in rest, "cwd cannot contain more placeholders")
    require(not has_control_chars(cwd), "cwd has control characters")
    require(".." not in rest.split("/"), "cwd must not contain '..'")


def required_permissions(action):
    """Port of OmPackageSecurity.requiredPermissions."""
    result = set()
    if action["type"] == "editor_selection":
        result.add("editor.selection")
    kind = action["runner"].get("kind")
    if kind == "terminal_command":
        result.add("terminal.exec")
    elif kind in ("http_translate", "open_url"):
        result.add("network.https")
    elif kind == "copy_transformed":
        result.add("clipboard.write")
        if action["type"] == "file_action":
            result.add("file.read")
    return result


def check_runner(runner, action, permissions, where, setting_keys):
    require(isinstance(runner, dict), f"{where}: runner must be an object")
    kind = runner.get("kind")
    require(isinstance(kind, str) and kind in RUNNER_KINDS,
            f"{where}: runner kind not allowed: {kind!r}")
    missing = required_permissions({"type": action["type"], "runner": runner}) - permissions
    require(not missing, f"{where}: needs the permissions {sorted(missing)}")
    if kind == "terminal_command":
        require(action["type"] != "editor_selection",
                f"{where}: terminal_command does not work in an editor_selection")
        check_keys(runner, {"kind", "commandTemplate", "cwd"}, f"{where}.runner")
        allowed = {"path", "dir", "name", "stem", "ext"} | {f"setting.{k}" for k in setting_keys}
        unknown = set(PLACEHOLDER_RE.findall(runner["commandTemplate"])) - allowed
        require(not unknown, f"{where}: unknown placeholders: {sorted(unknown)}")
        check_command_template(runner["commandTemplate"])
        check_cwd(runner.get("cwd"))
    elif kind == "http_translate":
        require(action["type"] == "editor_selection",
                f"{where}: http_translate only works in an editor_selection")
        check_keys(runner, {"kind", "endpoint", "defaultTargetLang", "timeoutMs"}, f"{where}.runner")
        require(is_safe_https_url(runner["endpoint"]), f"{where}: endpoint must be a safe https:// URL")
        require(matches(LANG_RE, runner["defaultTargetLang"]),
                f"{where}: invalid defaultTargetLang")
        timeout = runner["timeoutMs"]
        require(type(timeout) is int and 1000 <= timeout <= 10000,
                f"{where}: timeoutMs must be between 1000 and 10000")
    elif kind == "copy_transformed":
        check_keys(runner, {"kind", "transform"}, f"{where}.runner")
        require(runner["transform"] in TRANSFORMS, f"{where}: unknown transform")
    else:  # open_url
        check_keys(runner, {"kind", "urlTemplate"}, f"{where}.runner")
        template = runner["urlTemplate"]
        authority = template.split("://", 1)[-1]
        authority = authority.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        require("{" not in authority, f"{where}: the host cannot be a placeholder")
        require(is_safe_https_url(URL_PLACEHOLDER_RE.sub("x", template)),
                f"{where}: urlTemplate must be a safe https:// URL")


def check_settings(settings, where="settings"):
    require(isinstance(settings, list) and len(settings) <= 24, f"{where} must be a list (<= 24)")
    seen = set()
    for index, setting in enumerate(settings):
        s_where = f"{where}[{index}]"
        check_keys(setting, {"key", "title", "type"}, s_where,
                   {"defaultValue", "options", "description", "optionsCommand", "reinstall"})
        require(matches(SETTING_KEY_RE, setting["key"]), f"{s_where}: invalid key")
        require(setting["key"] not in seen, f"{s_where}: duplicate key {setting['key']!r}")
        seen.add(setting["key"])
        require(is_text(setting["title"]) and len(setting["title"]) <= 80,
                f"{s_where}: title must be non-empty (<= 80)")
        require(setting["type"] in SETTING_TYPES, f"{s_where}: invalid type {setting['type']!r}")
        require(len(setting.get("description", "")) <= 300, f"{s_where}: description too long (<= 300)")
        if setting["type"] == "select":
            opts = setting.get("options")
            require(isinstance(opts, list) and opts and all(is_text(o) for o in opts),
                    f"{s_where}: select requires non-empty options list")
    return seen


def check_screenshots(screenshots, where="screenshots"):
    require(isinstance(screenshots, list) and len(screenshots) <= 8, f"{where} must be a list (<= 8)")
    for shot in screenshots:
        require(is_text(shot), f"{where}: URL must be non-empty")
        require(is_safe_https_url(shot), f"{where}: must be a safe https:// URL: {shot!r}")
        if shot.startswith(RAW_BASE):
            require((ROOT / shot[len(RAW_BASE):]).is_file(),
                    f"{where}: not in the repository: {shot!r}")


def check_translations(translations):
    require(len(translations) <= 40, "too many translations")
    for language, texts in translations.items():
        require(matches(LANG_RE, language), f"translations: invalid language {language!r}")
        check_keys(texts, set(), f"translations.{language}", {"description"})
        require(len(texts.get("description", "")) <= 2000, f"translations.{language}: description too long")


def check_icon(folder, relative):
    require(is_text(relative), "icon path must be a non-empty string")
    require(not relative.startswith("/") and "\\" not in relative and ":" not in relative
            and all(part not in ("", ".", "..") for part in relative.split("/")),
            f"unsafe icon path: {relative!r}")
    path = folder / relative
    require(path.is_file(), f"icon not found: {relative}")
    data = path.read_bytes()
    require(data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR" and len(data) > 33,
            f"not a PNG file: {relative}")
    width, height, depth, color_type = struct.unpack(">IIBB", data[16:26])
    require(width == height and width in ICON_SIZES and (depth, color_type) == (8, 6),
            f"icon must be a square 8-bit RGBA PNG of {min(ICON_SIZES)} to {max(ICON_SIZES)} px: {relative}")


def check_common(manifest, fmt):
    require(manifest["format"] == fmt, f"format must be {fmt!r}")
    require(type(manifest["schemaVersion"]) is int and manifest["schemaVersion"] == SCHEMA_VERSION,
            f"schemaVersion must be {SCHEMA_VERSION}")
    require(matches(ID_RE, manifest["id"]), f"invalid id: {manifest['id']!r}")
    require(matches(VERSION_RE, manifest["version"]), "version must look like 1.2.3")
    for key in ("name", "author", "description"):
        require(is_text(manifest[key]), f"{key} must be a non-empty string")
    require(len(manifest["name"]) <= 80, "name is too long (<= 80)")
    require(len(manifest["author"]) <= 80, "author is too long (<= 80)")
    require(len(manifest["description"]) <= 2000, "description is too long (<= 2000)")


def check_plugin(folder, manifest):
    check_keys(manifest, COMMON_KEYS, "manifest", OPTIONAL_PLUGIN_KEYS)
    check_common(manifest, "omplugin")
    setting_keys = check_settings(manifest.get("settings", []))
    if "screenshots" in manifest:
        check_screenshots(manifest["screenshots"])
    if "credit" in manifest:
        credit = manifest["credit"]
        require(isinstance(credit, dict), "credit must be an object")
        check_keys(credit, {"name", "author", "url"}, "credit", {"license"})
        for key in credit.keys() - {"url"}:
            require(is_text(credit[key]) and len(credit[key]) <= 60,
                    f"credit.{key} must be text (<= 60 chars)")
        require(is_safe_https_url(credit["url"]), "credit.url must be an https:// address")
    if "category" in manifest:
        require(is_text(manifest["category"]) and len(manifest["category"]) <= 32,
                "category must be a non-empty string (<= 32 chars)")
    if "minVersionCode" in manifest:
        require(type(manifest["minVersionCode"]) is int and manifest["minVersionCode"] >= 0,
                "minVersionCode must be a number")
    permissions = manifest["permissions"]
    require(isinstance(permissions, list) and all(isinstance(p, str) for p in permissions),
            "permissions must be a list of strings")
    require(len(set(permissions)) == len(permissions), "duplicate permissions")
    unknown = set(permissions) - PERMISSIONS
    require(not unknown, f"permissions not allowed: {sorted(unknown)}")

    actions = manifest["actions"]
    require(isinstance(actions, list) and 1 <= len(actions) <= 32,
            "actions must be a list of 1 to 32 actions")
    seen = set()
    for index, action in enumerate(actions):
        where = f"actions[{index}]"
        require(isinstance(action, dict), f"{where} must be an object")
        kind = action.get("type")
        require(isinstance(kind, str) and kind in ACTION_TYPES,
                f"{where}: type not allowed: {kind!r}")
        keys = {"id", "type", "title", "icon", "runner"}
        if kind == "file_action":
            keys.add("extensions")
        check_keys(action, keys, where)
        require(matches(ACTION_ID_RE, action["id"]), f"{where}: invalid id")
        require(action["id"] not in seen, f"{where}: duplicate id {action['id']!r}")
        seen.add(action["id"])
        require(is_text(action["title"]) and len(action["title"]) <= 80,
                f"{where}: title must be non-empty (<= 80)")
        require(matches(ICON_NAME_RE, action["icon"]), f"{where}: invalid icon name")
        if kind == "file_action":
            extensions = action["extensions"]
            require(isinstance(extensions, list) and extensions and len(extensions) <= 128
                    and all(matches(EXTENSION_RE, e) for e in extensions),
                    f"{where}: extensions must be lowercase and without a dot")
        elif kind == "folder_action":
            require(action["runner"].get("kind") == "terminal_command",
                    f"{where}: a folder_action needs a terminal_command")
        check_runner(action["runner"], action, set(permissions), where, setting_keys)

    check_translations(manifest.get("translations", {}))
    icon_rel = manifest.get("icon", "icon.png")
    check_icon(folder, icon_rel)
    return {icon_rel}


def package_files(folder, assets):
    """Return the files to ship, rejecting anything the manifest does not use."""
    found = {}
    for path in folder.rglob("*"):
        relative = path.relative_to(folder)
        require(not path.is_symlink(), f"symlinks are not allowed: {relative}")
        # Screenshots are downloaded when the details are opened, not installed.
        if relative.parts[0] == "screenshots":
            continue
        if path.is_file() and not any(part.startswith(".") for part in relative.parts):
            found[relative.as_posix()] = path
    extra = found.keys() - assets - {"manifest.json", "preview.png"}
    require(not extra, f"files not referenced by the manifest: {sorted(extra)}")
    return {k: v for k, v in found.items() if k != "preview.png"}


def build_zip(files):
    """Build byte-for-byte reproducible ZIP data.

    Entries are stored, not deflated: deflate output varies between zlib
    versions, and the PNGs are already compressed.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, ZIP_TIMESTAMP)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            data = files[name].read_bytes()
            # Text files can be checked out with CRLF on Windows: normalize so the
            # package is byte-for-byte the same on every platform.
            if name == "manifest.json":
                data = data.replace(b"\r\n", b"\n")
            archive.writestr(info, data)
    return buffer.getvalue()


def build_all():
    """Return (packages by filename, registry), or raise with every error found."""
    packages, errors, seen_ids = {}, [], set()
    registry = {
        "schemaVersion": SCHEMA_VERSION,
        "name": "OMREA Plugins",
        "description": "Reverse-engineering plugins (.omplugin) for OpenManager, by anhot11",
        "homepage": HOMEPAGE,
        "items": [],
    }
    for manifest_path in sorted((ROOT / "plugins").glob("*/manifest.json")):
        folder = manifest_path.parent
        try:
            require(matches(SLUG_RE, folder.name), "folder name must be kebab-case")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"),
                                  object_pairs_hook=unique_object)
            assets = check_plugin(folder, manifest)
            require(manifest["id"] not in seen_ids, f"duplicate id: {manifest['id']}")
            data = build_zip(package_files(folder, assets))
        except (ManifestError, ValueError, OSError) as error:
            errors.append(f"plugins/{folder.name}: {error}")
            continue
        seen_ids.add(manifest["id"])
        filename = f"{folder.name}-{manifest['version']}.omplugin"
        packages[filename] = data
        entry = {
            "format": "omplugin",
            "id": manifest["id"],
            "name": manifest["name"],
            "version": manifest["version"],
            "author": manifest["author"],
            "description": manifest["description"],
            "downloadUrl": DOWNLOAD_BASE + filename,
            "sha256": hashlib.sha256(data).hexdigest(),
            "sizeBytes": len(data),
            "permissions": manifest["permissions"],
            "tags": ["plugin", folder.name],
        }
        if manifest.get("category"):
            entry["category"] = manifest["category"]
        icon_rel = manifest.get("icon", "icon.png")
        if (folder / icon_rel).is_file():
            # Up to 3.6.22 the app kept an image forever: a new icon needs a new address.
            digest = hashlib.sha256((folder / icon_rel).read_bytes()).hexdigest()[:8]
            entry["iconUrl"] = f"{RAW_BASE}plugins/{folder.name}/{icon_rel}?v={digest}"
        shots = list(manifest.get("screenshots", []))
        if not shots and (folder / "preview.png").is_file():
            shots = [f"{RAW_BASE}plugins/{folder.name}/preview.png"]
        if shots:
            entry["screenshots"] = shots
        if manifest.get("settings"):
            entry["settings"] = manifest["settings"]
        if manifest.get("translations"):
            entry["translations"] = manifest["translations"]
        if manifest.get("credit"):
            entry["credit"] = manifest["credit"]
        if manifest.get("minVersionCode"):
            entry["minVersionCode"] = manifest["minVersionCode"]
        registry["items"].append(entry)
    if errors:
        raise ManifestError("\n".join(errors))
    return packages, registry


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate keys in manifest.json")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="verify dist/ and registry.json without writing anything")
    args = parser.parse_args()

    try:
        packages, registry = build_all()
    except ManifestError as error:
        print(error, file=sys.stderr)
        return 1

    outputs = {DIST / name: data for name, data in packages.items()}
    outputs[REGISTRY] = (json.dumps(registry, indent=2, ensure_ascii=False) + "\n").encode()

    if args.check:
        stale = [path.relative_to(ROOT).as_posix() for path, data in outputs.items()
                 if not path.is_file() or path.read_bytes() != data]
        if stale:
            print("out of date: " + ", ".join(stale), file=sys.stderr)
            return 1
    else:
        DIST.mkdir(exist_ok=True)
        for path, data in outputs.items():
            path.write_bytes(data)

    for entry in registry["items"]:
        filename = entry["downloadUrl"].rsplit("/", 1)[1]
        print(f"{entry['sha256']}  {entry['sizeBytes']:>6}  {filename}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
