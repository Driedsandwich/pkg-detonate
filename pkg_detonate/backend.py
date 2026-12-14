"""Operations used by the audit, independent of storage and compute."""

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
from typing import Protocol


class Sample(str, Enum):
    POLITE = "polite"
    STARTUP = "startup"
    COPY_CANARY = "copy_canary"


@dataclass(frozen=True)
class Volume:
    disk_id: str
    branch: str | None = None


@dataclass(frozen=True)
class Checkpoint:
    volume: Volume
    name: str


@dataclass(frozen=True)
class FileChange:
    path: str
    change: str
    kind: str = "file"
    added_lines: list[str] | None = None
    removed_lines: list[str] | None = None
    from_path: str | None = None


@dataclass(frozen=True)
class NetworkAttempt:
    host: str
    port: int
    transport: str
    outcome: str


@dataclass(frozen=True)
class Execution:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    network_attempts: list[NetworkAttempt] = field(default_factory=list)


@dataclass(frozen=True)
class Search:
    paths: list[str]
    stopped_reason: str


class AuditBackend(Protocol):
    name: str

    def create_disk(self, name: str) -> Volume: ...
    def write_file(self, volume: Volume, key: str, content: bytes) -> None: ...
    def read_file(self, volume: Volume, key: str) -> bytes: ...
    def checkpoint(self, volume: Volume, name: str) -> Checkpoint: ...
    def work_volume(self, disk: Volume) -> Volume: ...
    def execute(self, volume: Volume, sample: Sample) -> Execution: ...
    def diff(self, before: Checkpoint, after: Checkpoint) -> list[FileChange]: ...
    def search_checkpoint(self, point: Checkpoint, directory: str, literal: str) -> Search: ...
    def delete_disk(self, disk: Volume) -> None: ...


def compare_file_contents(before: dict[str, bytes], after: dict[str, bytes]) -> list[FileChange]:
    changes = []
    for key in sorted(before.keys() | after.keys()):
        old = before.get(key)
        new = after.get(key)
        if old == new:
            continue
        change = "added" if old is None else "removed" if new is None else "modified"
        added, removed = _line_changes(old or b"", new or b"")
        changes.append(FileChange(key, change, added_lines=added, removed_lines=removed))
    return changes


def _line_changes(old: bytes, new: bytes) -> tuple[list[str] | None, list[str] | None]:
    if b"\x00" in old or b"\x00" in new:
        return None, None
    try:
        old_lines = old.decode("utf-8").splitlines(keepends=True)
        new_lines = new.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        return None, None

    added, removed = [], []
    for tag, i, j, k, l in SequenceMatcher(None, old_lines, new_lines).get_opcodes():
        if tag != "equal":
            added.extend(line.rstrip("\r\n") for line in new_lines[k:l])
            removed.extend(line.rstrip("\r\n") for line in old_lines[i:j])
    return added, removed
