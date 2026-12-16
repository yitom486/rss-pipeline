"""Read an explicitly selected service environment without overriding the process."""
import os
from pathlib import Path


def load_env(path: Path):
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                os.environ.setdefault(key.strip(), value.strip())
