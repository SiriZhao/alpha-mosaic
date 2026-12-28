"""Bounded local market snapshots, replaced atomically per source and instrument."""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from pydantic import BaseModel

from alphamosaic.common.locking import publish_snapshot
from alphamosaic.core.contracts import utc_now

# Coalesce simultaneous requests in a process. No lock files survive a crash.
_LOCKS = [Lock() for _ in range(127)]


class MarketCache:
    def __init__(self, directory: Path, ttl: float, slot: str, key: str) -> None:
        digest = hashlib.sha256(slot.encode()).hexdigest()
        self.lock = _LOCKS[int(digest, 16) % len(_LOCKS)]
        self.path = directory / f"{digest}.json"
        self.key = key
        self.ttl = ttl
        self.state = "MISS" if ttl else "DISABLED"

    def read[T: BaseModel](self, model: type[T]) -> T | None:
        if not self.ttl:
            return None
        try:
            if self.path.stat().st_size > 16_000_000:
                raise ValueError("unexpected cache size")
            envelope = json.loads(self.path.read_bytes())
            data = envelope["payload"]
            if hashlib.sha256(data.encode()).hexdigest() != envelope["sha256"]:
                raise ValueError("cache checksum mismatch")
            snapshot = json.loads(data)
            if snapshot["key"] != self.key:
                return None
            age = (utc_now() - datetime.fromisoformat(snapshot["stored_at"])).total_seconds()
            if not 0 <= age < self.ttl:
                self.state = "EXPIRED"
                return None
            result = model.model_validate(snapshot["value"])
            self.state = "HIT"
            return result
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            self.state = "REJECTED"
            return None

    def write(self, value: BaseModel) -> None:
        if not self.ttl:
            return
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = json.dumps(
                {
                    "key": self.key,
                    "stored_at": utc_now().isoformat(),
                    "value": value.model_dump(mode="json"),
                },
                separators=(",", ":"),
                allow_nan=False,
            )
            with NamedTemporaryFile(
                "w", dir=self.path.parent, delete=False, encoding="utf-8"
            ) as handle:
                temporary = Path(handle.name)
                json.dump(
                    {"payload": data, "sha256": hashlib.sha256(data.encode()).hexdigest()}, handle
                )
            publish_snapshot(temporary, self.path)
            temporary = None
        except OSError:
            self.state = "WRITE_FAILED"
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    self.state = "WRITE_FAILED"
