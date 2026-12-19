"""One-time move from the single-user data layout to users/owner/."""

import os
from pathlib import Path

LEGACY = ("photos", "knowledge.json")


def migrate_owner_data(data_dir):
    """Move the single-user layout into users/owner/ once. Safe to run on every start."""
    data_dir = Path(data_dir)
    target = data_dir / "users" / "owner"
    if target.exists() or not any((data_dir / name).exists() for name in LEGACY):
        return False
    target.mkdir(parents=True)
    for name in LEGACY:
        source = data_dir / name
        if source.exists():
            os.replace(source, target / name)
    return True
