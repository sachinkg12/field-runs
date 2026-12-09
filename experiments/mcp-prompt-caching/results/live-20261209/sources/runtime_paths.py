"""Portable locations for new runs; historical source snapshots stay unchanged."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def maven_repository():
    return Path(os.environ.get('FIELD_RUNS_MAVEN_REPO', ROOT / '.cache/maven')).expanduser().resolve()


def maven_relative(path):
    return str(Path(path).resolve().relative_to(maven_repository()))


def provider_key():
    key = os.environ.get('ANTHROPIC_API_KEY')
    if key:
        return key
    path = Path(os.environ.get('FIELD_RUNS_ENV_FILE', ROOT / '.env')).expanduser()
    if path.is_file():
        from dotenv import dotenv_values
        return dotenv_values(path).get('ANTHROPIC_API_KEY')
    return None
