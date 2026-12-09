#!/usr/bin/env python3
"""Load only application settings from .env; never execute shell content."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "OPENAI_API_KEY", "STUDIO_MODEL", "STUDIO_PORT", "RESEARCH_PORT",
    "STUDIO_RESEARCH_URL", "RESEARCH_PUBLIC_URL", "STUDIO_DATA_DIRECTORY",
    "STUDIO_REVISION_POLICY", "STUDIO_SEARCH_MODEL",
}

def environment(path=None):
    env = dict(os.environ)
    path = Path(path) if path else ROOT / ".env"
    if path.is_file():
        for number, line in enumerate(path.read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, separator, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if not separator:
                raise ValueError(f"Invalid configuration on line {number}; use NAME=value")
            if key not in ALLOWED:
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            # Values are literal: no command substitution, variable expansion or eval.
            if not env.get(key):
                env[key] = value
    if not env.get("OPENAI_API_KEY", "").strip():
        raise ValueError("OPENAI_API_KEY is missing. Set it in the environment or the project's ignored .env file. Keep it out of chat.")
    env["STUDIO_MODEL_MODE"] = "live"
    env.setdefault("STUDIO_MODEL", "gpt-4.1-mini")
    env.setdefault("STUDIO_DATA_DIRECTORY", "./.studio/live")
    return env

if __name__ == "__main__":
    import sys
    try:
        env = environment()
    except ValueError as error:
        sys.exit(str(error))
    print("Starting live mode; credentials remain in the backend environment.", flush=True)
    os.chdir(ROOT)
    os.execve(str(ROOT / "scripts/run.sh"), [str(ROOT / "scripts/run.sh")], env)
