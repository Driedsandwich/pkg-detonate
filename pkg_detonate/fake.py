"""Local backend using separate filesystem trees for disks and checkpoints."""

from pathlib import Path, PurePosixPath
from shutil import copytree, rmtree
from tempfile import TemporaryDirectory
from uuid import uuid4

from .backend import Checkpoint, Execution, FileChange, Sample, Search, Volume, compare_file_contents
from .fixtures import install_and_run


class FakeBackend:
    name = "fake"

    def __init__(self) -> None:
        self._temp = TemporaryDirectory(prefix="pkg-detonate-")
        self._root = Path(self._temp.name).resolve()
        self._live: dict[Volume, Path] = {}
        self._snapshots: dict[Checkpoint, Path] = {}

    def __enter__(self) -> "FakeBackend":
        return self

    def __exit__(self, *_: object) -> None:
        self._temp.cleanup()

    def create_disk(self, name: str) -> Volume:
        disk = Volume(f"{name}-{uuid4().hex}")
        path = self._root / uuid4().hex
        path.mkdir()
        live = path / "root"
        live.mkdir()
        self._live[disk] = live
        return disk

    def _home_path(self, volume: Volume, key: str) -> Path:
        relative = PurePosixPath(key)
        if (
            relative.parts[:1] != ("home",)
            or ".." in relative.parts
            or key != relative.as_posix()
        ):
            raise ValueError("A file key must stay inside the synthetic home/ tree.")
        root = self._live[volume]
        path = root.joinpath(*relative.parts)
        if not path.resolve().is_relative_to(root / "home"):
            raise ValueError("A file key must resolve inside the synthetic home/ tree.")
        return path

    def write_file(self, volume: Volume, key: str, content: bytes) -> None:
        path = self._home_path(volume, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def read_file(self, volume: Volume, key: str) -> bytes:
        return self._home_path(volume, key).read_bytes()

    def checkpoint(self, volume: Volume, name: str) -> Checkpoint:
        checkpoint = Checkpoint(volume, name)
        if checkpoint in self._snapshots:
            raise ValueError(f"Checkpoint already exists: {name}")
        path = self._live[volume].parent / uuid4().hex
        copytree(self._live[volume], path, symlinks=True)
        self._snapshots[checkpoint] = path
        return checkpoint

    def branch(self, source: Checkpoint, name: str) -> Volume:
        if not name:
            raise ValueError("A branch name is required.")
        volume = Volume(source.volume.disk_id, name)
        if volume in self._live:
            raise ValueError(f"Branch already exists: {name}")
        snapshot = self._snapshots[source]
        path = snapshot.parent / uuid4().hex
        copytree(snapshot, path, symlinks=True)
        self._live[volume] = path
        return volume

    def work_volume(self, disk: Volume) -> Volume:
        return self.branch(self.checkpoint(disk, "seed"), "audit")

    def execute(self, volume: Volume, sample: Sample) -> Execution:
        return install_and_run(self, volume, sample)

    def diff(self, before: Checkpoint, after: Checkpoint) -> list[FileChange]:
        if before.volume != after.volume:
            raise ValueError("Both checkpoints must belong to the same branch.")
        return compare_file_contents(
            _snapshot_files(self._snapshots[before]), _snapshot_files(self._snapshots[after])
        )

    def search(self, volume: Volume, directory: str, literal: str) -> Search:
        root = self._live[volume]
        return _search(root, self._home_path(volume, directory), literal)

    def search_checkpoint(self, point: Checkpoint, directory: str, literal: str) -> Search:
        directory = self._home_path(point.volume, directory).relative_to(self._live[point.volume])
        root = self._snapshots[point]
        return _search(root, root / directory, literal)

    def delete_disk(self, disk: Volume) -> None:
        if disk.branch is not None:
            raise ValueError("Delete the dedicated disk by its root volume.")
        rmtree(self._live[disk].parent)
        self._live = {volume: path for volume, path in self._live.items()
                      if volume.disk_id != disk.disk_id}
        self._snapshots = {point: path for point, path in self._snapshots.items()
                           if point.volume.disk_id != disk.disk_id}


def _regular_files(root: Path):
    return (path for path in root.rglob("*") if not path.is_symlink() and path.is_file())


def _snapshot_files(root: Path) -> dict[str, bytes]:
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in _regular_files(root)}


def _search(root: Path, directory: Path, literal: str) -> Search:
    needle = literal.encode()
    matches = [
        path.relative_to(root).as_posix()
        for path in _regular_files(directory)
        if needle in path.read_bytes()
    ]
    return Search(sorted(matches), "completed")
