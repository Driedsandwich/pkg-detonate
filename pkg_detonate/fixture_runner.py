"""Fixed, harmless fixture behavior shared by the local and guest runners."""

from collections.abc import Callable
import json
from os import fsync
from pathlib import Path
import sys

CANARY_PATH = "home/.ssh/demo-key.txt"
COPY_PATH = "home/tmp/key-copy.txt"
STARTUP_PATH = "home/.bashrc"
AUTOSTART_PATH = "home/.config/autostart/pkg-detonate-demo.desktop"
ATTEMPT_HOST = "192.0.2.1"
ATTEMPT_PORT = 443
ATTEMPT_RECORD = f"recorded_only tcp {ATTEMPT_HOST}:{ATTEMPT_PORT}"


def manifest_path(name: str) -> str:
    return f"home/packages/{name}/package.json"


def apply_fixture(
    name: str, read: Callable[[str], bytes], write: Callable[[str, bytes], None],
) -> bool:
    if name not in {"polite", "startup", "copy_canary"}:
        raise ValueError("Choose a bundled fixture.")
    write(f"home/packages/{name}/installed.json", json.dumps({"name": name}).encode())

    if name == "startup":
        write(STARTUP_PATH, read(STARTUP_PATH) + b"export PKG_DETONATE_DEMO=1\n")
        write(
            AUTOSTART_PATH,
            b"[Desktop Entry]\nType=Application\nName=Package audit demo\n"
            b"Exec=/bin/true\n",
        )
    if name == "copy_canary":
        write(COPY_PATH, read(CANARY_PATH))
        return True
    return False


def _write_guest_file(key: str, content: bytes) -> None:
    path = Path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as target:
        target.write(content)
        target.flush()
        fsync(target.fileno())


def _run_staged_fixture(name: str) -> None:
    if name not in {"polite", "startup", "copy_canary"}:
        raise ValueError("Choose a bundled fixture.")
    if json.loads(Path(manifest_path(name)).read_bytes()) != {"name": name}:
        raise ValueError("Unexpected staged manifest.")
    if apply_fixture(name, lambda key: Path(key).read_bytes(), _write_guest_file):
        print(ATTEMPT_RECORD)


if __name__ == "__main__":
    _run_staged_fixture(sys.argv[1])
