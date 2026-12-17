"""Read settings from environment variables, with an optional .env file.

Secrets and machine-specific settings (licence server, Unity Cloud service account)
are never stored in the samples. Set them as environment variables, or copy
.env.example at the repository root to .env and fill it in. Variables that are
already set in the environment take precedence over the .env file.
"""
import os
from pathlib import Path

_loaded = False


def load_dotenv():
    """Load the first .env file found walking up from this file. No extra dependency needed."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    for folder in Path(__file__).resolve().parents:
        env_file = folder / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
            return


def get(name, default=None):
    load_dotenv()
    value = os.environ.get(name, "").strip()
    return value if value else default
