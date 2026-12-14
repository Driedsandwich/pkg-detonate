"""Command-line entry point for the fixture audit."""

import argparse
import json
from pathlib import Path
import sys

from .archil_backend import ArchilBackend
from .audit import audit_package, markdown_report
from .fake import FakeBackend
from .fixtures import load_sample


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m pkg_detonate")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="audit a bundled sample package")
    run.add_argument("package_dir", type=Path)
    backends = run.add_mutually_exclusive_group()
    backends.add_argument("--backend", choices=("fake", "archil-exec", "archil-sandbox"),
                          default="fake", help="where to run the fixture (default: fake)")
    backends.add_argument("--fake", dest="backend", action="store_const", const="fake",
                          help="shortcut for --backend fake")
    run.add_argument("--format", choices=("markdown", "json"), default="markdown")
    run.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    args = parser.parse_args(argv)

    try:
        sample = load_sample(args.package_dir)
        if args.backend == "fake":
            with FakeBackend() as backend:
                report = audit_package(backend, sample)
        else:
            report = audit_package(ArchilBackend.from_environment(args.backend), sample)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        color = args.color == "always" or (args.color == "auto" and sys.stdout.isatty())
        print(markdown_report(report, color=color), end="")
    return 0 if report["status"] == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())
