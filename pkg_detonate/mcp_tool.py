"""SDK-independent handler for the detonate_package MCP tool."""

from typing import Literal

from .audit import audit_package
from .backend import Sample
from .fake import FakeBackend
from .fixtures import SAMPLES_DIR, load_sample


def detonate_package(package: Literal["polite", "startup", "copy_canary"]) -> dict:
    """Audit one bundled package and return the CLI's structured report."""
    sample = Sample(package)
    sample = load_sample(SAMPLES_DIR / sample.value)
    with FakeBackend() as backend:
        return audit_package(backend, sample)
