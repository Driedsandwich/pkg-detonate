"""Built-in install behaviors for the three bundled, inert fixtures."""

import json
from pathlib import Path

from .backend import AuditBackend, Execution, NetworkAttempt, Sample, Volume
from .fixture_runner import ATTEMPT_HOST, ATTEMPT_PORT, apply_fixture

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


def load_sample(package_dir: Path) -> Sample:
    """Choose a bundled manifest by its directory, without importing its contents."""
    directory = package_dir.resolve()
    allowed = {SAMPLES_DIR / sample.value: sample for sample in Sample}
    if directory not in allowed:
        raise ValueError("Choose a bundled fixture in pkg_detonate/samples.")

    sample = allowed[directory]
    manifest = directory / "package.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError(f"Missing regular package.json for {sample.value}.")
    with manifest.open("rb") as source:
        metadata = json.loads(source.read(1024))
    if metadata != {"name": sample.value}:
        raise ValueError(f"Unexpected manifest for {sample.value}.")
    return sample


def install_and_run(backend: AuditBackend, volume: Volume, sample: Sample) -> Execution:
    """Install the selected fixture and apply its fixed actions inside home/."""
    recorded = apply_fixture(
        sample.value,
        lambda key: backend.read_file(volume, key),
        lambda key, content: backend.write_file(volume, key, content),
    )
    return Execution(0, network_attempts=fixture_attempts(recorded))


def fixture_attempts(recorded: bool) -> list[NetworkAttempt]:
    return [NetworkAttempt(ATTEMPT_HOST, ATTEMPT_PORT, "tcp", "recorded_only")] if recorded else []
