"""GaryCAD codegen — layered configuration + secret store.

Resolution order (highest priority first):
  1. process environment (os.environ)
  2. ~/.config/3d3d/forma.env      (GaryCAD-specific, writable via `python -m nim config set`)
  3. ~/.config/3d3d/credentials.env (shared 3D3D credential store)

This lets you drop an API key once (file) instead of exporting it every shell,
while still allowing a one-off `NVIDIA_API_KEY=... ` override in the environment.
Secrets written here land in forma.env with chmod 600.
"""

import os
import re

from forma_cad.old_names import both

CONFIG_DIR = os.path.expanduser("~/.config/3d3d")
GARY_ENV = os.path.join(CONFIG_DIR, "forma.env")
CREDENTIALS_ENV = os.path.join(CONFIG_DIR, "credentials.env")

# Files searched after os.environ, in order.
_FILE_SOURCES = [GARY_ENV, CREDENTIALS_ENV]


def _parse_env_file(path):
    """Parse a KEY=VALUE .env file. Tolerant of comments, blanks, quotes, `export`."""
    values = {}
    if not os.path.exists(path):
        return values
    try:
        with open(path) as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[len("export "):]
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key:
                    values[key] = val
    except OSError:
        pass
    return values


def get(name, default=None):
    """Resolve a config value across env then the file sources."""
    if name in os.environ and os.environ[name] != "":
        return os.environ[name]
    for path in _FILE_SOURCES:
        vals = _parse_env_file(path)
        for known in both(name):
            if vals.get(known):
                return vals[known]
    return default


def source_of(name):
    """Where a value is coming from: 'env', a file path, or None."""
    if os.environ.get(name):
        return "env"
    for path in _FILE_SOURCES:
        vals = _parse_env_file(path)
        if any(vals.get(known) for known in both(name)):
            return path
    return None


def set_key(name, value, path=GARY_ENV):
    """Write/update KEY=VALUE in forma.env. Creates dir (700) and file (600)."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("setting name must be an environment variable name")
    if not isinstance(value, str) or any(char in value for char in "\r\n\0"):
        raise ValueError("setting value must be a single line without NUL characters")
    if name == "GARY_AI_URL" and value != get(name) and get("GARY_AI_KEY"):
        set_key("GARY_AI_KEY", "", path)        # the key was for the service at the old address
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    lines = []
    found = False
    if os.path.exists(path):
        with open(path) as f:
            lines = f.read().splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped[len("export "):] if stripped.startswith("export ") else stripped
        key = key.partition("=")[0].strip()
        if key == name:
            lines[i] = f"{name}={value}"
            found = True
            break
    if not found:
        lines.append(f"{name}={value}")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o600)
    return path


def mask(value):
    """Mask a secret for display: keep first/last few chars."""
    if not value:
        return "(unset)"
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}…{value[-4:]} ({len(value)} chars)"
