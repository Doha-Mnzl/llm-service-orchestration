"""Each container refreshes its own lease while both subscriptions are active."""
import time
from pathlib import Path

LEASE = Path("/tmp/analysis-consumers.ready")


def ready():
    try:
        return 0 <= time.time() - LEASE.stat().st_mtime < 4
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    raise SystemExit(0 if ready() else 1)
