"""Atomic, integrity-checked storage for public Lantern runtime state."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
from pathlib import Path

from ..contracts import name


_FORMAT = "lantern.state.v1"
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _canonical_json(payload):
    try:
        return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as error:
        raise TypeError("state payload must be JSON-compatible and finite") from error


class JsonStateStore:
    """Persist public state as an atomic envelope with a content digest.

    The store deliberately accepts plain JSON-like values only.  Callers keep
    executable handlers and private runtime objects in memory, then persist
    the result of their public ``export_state`` methods through this boundary.
    """

    def __init__(self, directory):
        if not isinstance(directory, (str, os.PathLike)):
            raise TypeError("state store directory must be a path")
        self.directory = Path(directory)

    def _path(self, key):
        name(key)
        if _KEY_PATTERN.fullmatch(key) is None:
            raise ValueError("state key must contain only letters, digits, dot, dash or underscore")
        return self.directory / f"{key}.json"

    def save(self, key, payload):
        """Atomically replace one state file and return its path."""
        target = self._path(key)
        canonical = _canonical_json(payload)
        envelope = {
            "format": _FORMAT,
            "payload": json.loads(canonical),
            "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        }
        encoded = json.dumps(envelope, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False) + "\n"
        self.directory.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(
                dir=self.directory, prefix=f".{target.stem}.", suffix=".tmp")
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
            temporary = None
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        return target

    def load(self, key):
        """Load and verify one public state payload."""
        target = self._path(key)
        try:
            with target.open("r", encoding="utf-8") as stream:
                envelope = json.load(stream)
        except json.JSONDecodeError as error:
            raise ValueError("state file is not valid JSON") from error
        if not isinstance(envelope, dict) or set(envelope) != {"format", "payload", "sha256"}:
            raise ValueError("state file has an unexpected envelope")
        if envelope["format"] != _FORMAT:
            raise ValueError("state file format is unsupported")
        digest = envelope["sha256"]
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("state file has an invalid digest")
        canonical = _canonical_json(envelope["payload"])
        actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(digest, actual):
            raise ValueError("state file integrity check failed")
        return envelope["payload"]

    def exists(self, key):
        return self._path(key).is_file()
