"""Progress events for the watcher app: one line per event on stdout, prefixed so
they can be told apart from the SDK's own log output on the same stream."""
from __future__ import annotations

import json
import sys
import time

PREFIX = "@@EVT "
_enabled = False
_t0 = time.time()


def enable(on: bool = True) -> None:
    global _enabled
    _enabled = on


def emit(kind: str, **data) -> None:
    data = {"type": kind, "t": round(time.time() - _t0, 3), **data}
    if _enabled:
        sys.stdout.write(PREFIX + json.dumps(data, default=str) + "\n")
        sys.stdout.flush()
    else:
        msg = data.get("message") or data.get("stage") or ""
        pct = f" {data['percent']:.0f}%" if "percent" in data else ""
        print(f"[{kind}]{pct} {msg}".rstrip(), flush=True)


def stage(name: str, message: str, percent: float) -> None:
    emit("stage", stage=name, message=message, percent=percent)


def warn(message: str) -> None:
    emit("warning", message=message)
