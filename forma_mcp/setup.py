"""`garycad setup`: add GaryCAD to the agent apps on this computer.

It shows what it will write, keeps a copy of the file as it was, and changes no other entry. Where the
app reads skills it also puts in GaryCAD's, which says how to work with the tools. Each app's file and
format was checked against the page in `docs` on 2026-12-22, and its skills folder on 2026-12-23.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
import re
import sys
import time
from typing import Callable

from . import launch
from .place import user_data

NAME, OLD_NAME = "garycad", "forma"
SKILL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills-garycad", NAME, "SKILL.md")


class CannotEdit(ValueError):
    """The file is not one this can change safely. Nothing was written."""


@dataclass(frozen=True)
class App:
    key: str
    title: str
    docs: str
    files: Callable[["Computer"], list[str]]      # where its settings are, the one it reads first
    signs: Callable[["Computer"], list[str]]      # any of these says the app is here
    entry: Callable[[list[str]], dict]
    form: str                                     # json:<key>, toml or yaml
    after: str = "Restart it."
    skills: Callable[["Computer"], str] | None = None      # its folder of the person's own skills, if it reads any


@dataclass(frozen=True)
class Computer:
    system: str
    home: str
    env: dict

    def under(self, *parts: str) -> str:
        return os.path.join(self.home, *parts)

    def settings(self, *parts: str) -> str:
        """The per-user settings folder of desktop apps."""
        if self.system == "win32":
            return os.path.join(self.env.get("APPDATA") or self.under("AppData", "Roaming"), *parts)
        if self.system == "darwin":
            return self.under("Library", "Application Support", *parts)
        return os.path.join(self.env.get("XDG_CONFIG_HOME") or self.under(".config"), *parts)


def _plain(command):
    return {"command": command[0], "args": command[1:]}


def _typed(command):
    return {"type": "stdio", **_plain(command)}


def _codex(command):
    # Codex gives a server 10 s to start and a tool 60 s unless told otherwise.
    return {**_plain(command), "startup_timeout_sec": 120, "tool_timeout_sec": 600}


def _goose(command):
    return {"type": "stdio", "name": NAME, "description": "Build, check and draw CAD parts", "enabled": True,
            "cmd": command[0], "args": command[1:], "envs": {}, "timeout": 600}


def _claude_code(pc):
    return [os.path.join(pc.env["CLAUDE_CONFIG_DIR"], ".claude.json") if pc.env.get("CLAUDE_CONFIG_DIR") else pc.under(".claude.json")]


def _codex_file(pc):
    return [os.path.join(pc.env.get("CODEX_HOME") or pc.under(".codex"), "config.toml")]


def _goose_file(pc):
    if pc.system == "win32":
        return [pc.settings("Block", "goose", "config", "config.yaml")]
    return [pc.under(".config", "goose", "config.yaml")]


def _windsurf_files(pc):
    """The editor reads the first. Newer versions keep Cascade's own list in the second."""
    newer = pc.settings("devin", "mcp_config.json") if pc.system == "win32" else pc.under(".config", "devin", "mcp_config.json")
    both = [pc.under(".codeium", "windsurf", "mcp_config.json"), newer]
    return [p for p in both if os.path.isdir(os.path.dirname(p))] or both[:1]


def _shared_skills(pc):
    """Codex, Goose and Gemini CLI all read this one."""
    return pc.under(".agents", "skills")


APPS = (
    App("claude-code", "Claude Code", "https://code.claude.com/docs/en/mcp", _claude_code,
        lambda pc: [*_claude_code(pc), pc.under(".claude")], _typed, "json:mcpServers", "Start a new session.",
        lambda pc: os.path.join(pc.env.get("CLAUDE_CONFIG_DIR") or pc.under(".claude"), "skills")),
    App("claude-desktop", "Claude Desktop", "https://modelcontextprotocol.io/docs/develop/connect-local-servers",
        lambda pc: [pc.settings("Claude", "claude_desktop_config.json")], lambda pc: [pc.settings("Claude")], _plain, "json:mcpServers",
        "Quit it fully and open it again."),
    App("codex", "Codex", "https://developers.openai.com/codex/mcp", _codex_file,
        lambda pc: [os.path.dirname(_codex_file(pc)[0])], _codex, "toml", "Start a new session.", _shared_skills),
    App("cursor", "Cursor", "https://cursor.com/docs/mcp", lambda pc: [pc.under(".cursor", "mcp.json")],
        lambda pc: [pc.under(".cursor"), pc.settings("Cursor")], _typed, "json:mcpServers", "Turn GaryCAD on under Settings, MCP.",
        lambda pc: pc.under(".cursor", "skills")),
    App("vscode", "VS Code", "https://code.visualstudio.com/docs/agents/reference/mcp-configuration",
        lambda pc: [pc.settings("Code", "User", "mcp.json")], lambda pc: [pc.settings("Code", "User")], _typed, "json:servers",
        "Start GaryCAD from the command MCP: List Servers.", lambda pc: pc.under(".copilot", "skills")),
    App("windsurf", "Windsurf", "https://docs.windsurf.com/windsurf/cascade/mcp", _windsurf_files,
        lambda pc: [pc.under(".codeium", "windsurf"), pc.settings("devin")], _plain, "json:mcpServers", "Press refresh in Cascade's MCP list.",
        lambda pc: pc.under(".codeium", "windsurf", "skills")),
    App("goose", "Goose", "https://github.com/block/goose/blob/main/documentation/docs/guides/config-files.md", _goose_file,
        lambda pc: [os.path.dirname(_goose_file(pc)[0])], _goose, "yaml", "Start a new session.", _shared_skills),
    App("gemini", "Gemini CLI", "https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md",
        lambda pc: [pc.under(".gemini", "settings.json")], lambda pc: [pc.under(".gemini")], _plain, "json:mcpServers", "Start a new session.",
        _shared_skills),
)


def here() -> Computer:
    return Computer(sys.platform, os.path.expanduser("~"), dict(os.environ))


# ------------------------------------------------------------------------------ one file
def changed(text: str, form: str, entry: dict | None) -> str:
    """The settings text with GaryCAD's entry set, or taken out when `entry` is None. All else as it was.
    The entry from when it was called FORMA goes too: the app would start the same tools twice."""
    kind, _, group = form.partition(":")
    edit = {"json": _json, "toml": _toml, "yaml": _yaml}[kind]
    return edit(edit(text, group, None, OLD_NAME), group, entry)


def _json(text, group, entry, name=NAME):
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError as error:
        raise CannotEdit(f"it is not plain JSON ({error}); it may hold comments") from None
    if not isinstance(data, dict) or not isinstance(data.get(group, {}), dict):
        raise CannotEdit(f"it does not hold a {group} list")
    if entry is None:
        if name not in data.get(group, {}):
            return text
        del data[group][name]
    else:
        data.setdefault(group, {})[name] = entry
    spaces = re.search(r"^\{\s*?\n([ \t]+)", text)
    one_line = bool(text.strip()) and "\n" not in text.strip() and text.strip() != "{}"
    out = json.dumps(data, ensure_ascii=False, indent=None if one_line else spaces.group(1) if spaces else 2,
                     separators=(",", ":") if one_line and '": ' not in text else None)
    return out + ("\n" if text.endswith("\n") or not text.strip() else "")


def _toml_value(value) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_toml_value(v)}" for k, v in value.items()) + " }"
    return json.dumps(value, ensure_ascii=False)         # strings and whole numbers are written alike


def _toml(text, _group, entry, name=NAME):
    import tomllib
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise CannotEdit(f"it is not valid TOML ({error})") from None
    kept, ours = [], False
    for line in text.splitlines(keepends=True):
        header = re.match(r"\s*\[+\s*([^\]]+?)\s*\]+", line)
        if header:
            ours = re.fullmatch(rf'mcp_servers\s*\.\s*"?{name}"?(\s*\..*)?', header.group(1)) is not None
        if not ours:
            kept.append(line)
    out = "".join(kept)
    if entry is not None:
        block = f"[mcp_servers.{name}]\n" + "".join(f"{key} = {_toml_value(value)}\n" for key, value in entry.items())
        out = (out.rstrip("\n") + "\n\n" if out.strip() else "") + block
    # Read it back: everything but GaryCAD's entry has to be the same as before.
    want = json.loads(json.dumps(before, default=str))
    servers = want.setdefault("mcp_servers", {})
    servers.pop(name, None)
    if entry is not None:
        servers[name] = entry
    got = json.loads(json.dumps(tomllib.loads(out), default=str))
    got.setdefault("mcp_servers", {})
    if got != want:
        raise CannotEdit("GaryCAD is written there in a way that cannot be replaced safely")
    return out


def _yaml(text, _group, entry, name=NAME):
    """Goose. Only the lines of `extensions: garycad:` are touched, so comments and order stay."""
    lines = text.splitlines()
    top = next((i for i, line in enumerate(lines) if re.match(r"extensions\s*:", line)), None)
    if top is not None and not re.fullmatch(r"extensions\s*:\s*(\{\s*\})?\s*(#.*)?", lines[top]):
        raise CannotEdit("extensions is written on one line")
    if any("\t" in line[:len(line) - len(line.lstrip())] for line in lines):
        raise CannotEdit("it is indented with tabs")
    end = len(lines) if top is None else next(
        (i for i in range(top + 1, len(lines)) if lines[i].strip() and not lines[i].startswith((" ", "#"))), len(lines))
    inside = [] if top is None else lines[top + 1:end]
    first = next((line for line in inside if line.strip() and not line.lstrip().startswith("#")), "  x")
    pad = first[:len(first) - len(first.lstrip())]
    start = next((i for i, line in enumerate(inside) if re.match(rf"{pad}[\"']?{name}[\"']?\s*:", line)), None)
    if start is not None:
        stop = next((i for i in range(start + 1, len(inside))
                     if inside[i].strip() and len(inside[i]) - len(inside[i].lstrip()) <= len(pad)), len(inside))
        while stop > start + 1 and not inside[stop - 1].strip():
            stop -= 1                               # blank lines stay with what comes after
        del inside[start:stop]
    if entry is not None:                           # JSON values are YAML values
        inside = [f"{pad}{name}:", *(f"{pad * 2}{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in entry.items()), *inside]
    elif start is None:
        return text
    if top is None:
        lines += ["extensions:", *inside]
    else:
        empty = not any(line.strip() and not line.lstrip().startswith("#") for line in inside)
        lines[top:end] = ["extensions: {}" if empty else re.sub(r"\{\s*\}\s*", "", lines[top]).rstrip(), *inside]
    return "\n".join(lines) + "\n"


def current(text: str, form: str) -> bool:
    """Is GaryCAD in it already?"""
    try:
        return changed(text, form, None) != text
    except CannotEdit:
        return False


def shown(app: App, entry: dict) -> str:
    """The entry as it would stand alone in the app's file."""
    return changed("", app.form, entry).rstrip("\n")


def read(path: str) -> str:
    try:
        with open(path, encoding="utf-8-sig") as stream:
            return stream.read()
    except FileNotFoundError:
        return ""


def write(path: str, text: str) -> str | None:
    """Replace the file in one step. Returns where the copy of the old one is."""
    path, copy = os.path.realpath(path), None         # a linked settings file stays linked
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = 0o600
    if os.path.exists(path):
        mode = os.stat(path).st_mode & 0o777
        name = f"{path}.before-garycad-{time.strftime('%Y%m%d-%H%M%S')}"
        copy = next(c for c in (name, *(f"{name}-{n}" for n in range(2, 1000))) if not os.path.exists(c))
        with open(path, "rb") as old, open(os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as new:
            new.write(old.read())
    draft = f"{path}.garycad-draft"
    with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode), "w", encoding="utf-8", newline="") as stream:
        stream.write(text)
    os.replace(draft, path)
    return copy


# ------------------------------------------------------------------------------ the command
def found(pc: Computer) -> list[App]:
    return [app for app in APPS if any(os.path.exists(p) for p in app.signs(pc))]


def chosen(answer: str, apps: list[App]) -> list[App]:
    """`1 3`, `all`, `cursor, codex` or nothing."""
    words = [w for w in re.split(r"[\s,]+", answer.strip().lower()) if w]
    if words == ["all"]:
        return apps
    picked = []
    for word in words:
        by_number = apps[int(word) - 1] if word.isdigit() and 1 <= int(word) <= len(apps) else None
        app = by_number or next((a for a in APPS if a.key == word), None)
        if app is None:
            raise ValueError(f"{word!r} is not in the list")
        if app not in picked:
            picked.append(app)
    return picked


def apply(app: App, pc: Computer, entry: dict | None, say=print) -> bool:
    good = True
    for path in app.files(pc):
        old = read(path)
        try:
            new = changed(old, app.form, entry)
        except CannotEdit as why:
            say(f"  {path} was left alone: {why}. Add this to it by hand:\n{_indent(shown(app, entry))}" if entry else
                f"  {path} was left alone: {why}.")
            good = False
            continue
        if new == old:
            say(f"  {path}: nothing to change")
            continue
        copy = write(path, new)
        say(f"  {path}: {'removed' if entry is None else 'written'}{f', the old file is {os.path.basename(copy)}' if copy else ''}")
    if good:
        _skill(app, pc, entry is not None, say)
    if good and entry:
        say(f"  {app.after}")
    return good


def skill_file(app: App, pc: Computer) -> str | None:
    return os.path.join(app.skills(pc), NAME, "SKILL.md") if app.skills and os.path.exists(SKILL) else None


def _skill(app: App, pc: Computer, wanted: bool, say) -> None:
    """Put GaryCAD's skill in the app's folder, or take it out when no other app with GaryCAD reads it there."""
    path = skill_file(app, pc)
    if path is None:
        return
    old, ours = read(path), read(SKILL)
    if wanted:
        if old != ours:
            copy = write(path, ours)
            say(f"  {path}: written{f', the old file is {os.path.basename(copy)}' if copy else ''}")
        return
    shared = [a.title for a in APPS if a is not app and skill_file(a, pc) == path and any(current(read(p), a.form) for p in a.files(pc))]
    if shared:
        say(f"  {path} stays, {shared[0]} uses it")
    elif old == ours:
        os.remove(path)
        if not os.listdir(os.path.dirname(path)):
            os.rmdir(os.path.dirname(path))
        say(f"  {path}: removed")
    elif old:
        say(f"  {path} was left alone: it is not as GaryCAD wrote it.")


def _indent(text: str) -> str:
    return "\n".join("    " + line for line in text.splitlines())


def main(words: list[str], pc: Computer | None = None, ask=input, say=print) -> int:
    parser = argparse.ArgumentParser(prog="garycad setup", description="Add GaryCAD to the agent apps on this computer.",
                                     epilog="Apps: " + ", ".join(a.key for a in APPS))
    parser.add_argument("apps", nargs="*", metavar="app", help="which apps, or `all` that are found; asks when left out")
    parser.add_argument("--print", action="store_true", dest="only_show", help="show the change and write nothing")
    parser.add_argument("--full", action="store_true", help="give the app all 27 tools instead of the eight core ones")
    parser.add_argument("--remove", action="store_true", help="take GaryCAD out again")
    options = parser.parse_args(words)
    pc = pc or here()
    apps = found(pc)
    command = launch.command()

    def entry_of(app):
        entry = app.entry(command)
        if options.full:
            entry["envs" if app.form == "yaml" else "env"] = {"GARY_MCP_PROFILE": "full"}
        return entry

    if options.apps:
        try:
            picked = chosen(" ".join(options.apps), apps)
        except ValueError as error:
            say(f"{error}. Apps: {', '.join(a.key for a in APPS)}")
            return 2
    elif options.only_show:
        picked = apps or list(APPS)
    else:
        if not apps:
            say("No agent app was found. Name one to set it up anyway: " + ", ".join(a.key for a in APPS))
            return 1
        say("Agent apps on this computer:")
        for number, app in enumerate(apps, 1):
            has = any(current(read(p), app.form) for p in app.files(pc))
            say(f"  {number}  {app.title}{'  (has GaryCAD)' if has else ''}")
        try:
            picked = chosen(ask("Which ones? Numbers, `all`, or nothing to stop: "), apps)
        except (ValueError, EOFError, KeyboardInterrupt) as error:
            say(f"{error or 'No answer'}. Nothing was changed.")
            return 1
    if not picked:
        say("Nothing was changed.")
        return 0 if apps or options.apps else 1
    good = True
    for app in picked:
        say(f"\n{app.title}  ({app.docs})")
        if options.only_show or not options.remove:
            say("\n".join(f"  {'takes GaryCAD out of' if options.remove else 'in'} {path}" for path in app.files(pc)))
            if not options.remove:
                say(_indent(shown(app, entry_of(app))))
                if skill_file(app, pc):
                    say(f"  and the skill, how to work with GaryCAD, in {skill_file(app, pc)}")
        if not options.only_show:
            good &= apply(app, pc, None if options.remove else entry_of(app), say)
    if options.only_show:
        say("\nNothing was written.")
    elif not options.remove:
        say(f"\nParts go to {os.environ.get('GARY_DATA_DIR') or user_data()}")
    return 0 if good else 1
