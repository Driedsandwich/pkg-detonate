"""Check the Archil HTTP and SDK contracts with local fixtures and fake responses."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from uuid import uuid4

from pkg_detonate.__main__ import main
from pkg_detonate.archil_backend import ArchilBackend, ControlError, ControlPlane, NetworkPlanRequiredError
from pkg_detonate.audit import audit_package
from pkg_detonate.backend import Checkpoint, Sample, Volume
from pkg_detonate.fixture_runner import CANARY_PATH, COPY_PATH, STARTUP_PATH, manifest_path
from pkg_detonate.fixtures import SAMPLES_DIR

DISK_ID = "dsk-0123456789abcdef"
DISK_URL = f"/api/disks/{DISK_ID}"
SID = "019d158e-7100-7000-8000-0123456789ab"
SANDBOX_URL = f"/api/sandboxes/{SID}"
REGION = "aws-us-east-1"


class FakeResponse(BytesIO):
    def __init__(self, status, data):
        super().__init__(json.dumps({"success": True, "data": data}).encode())
        self.status = status


class FakeArchil:
    def __init__(self, root):
        self.root = root
        self.calls = []
        self.http_calls = []
        self.headers = []
        self.errors = {}
        self.policy = {"egress": {"default": "deny", "allow": ["pypi.org"]}}
        self.status = "pending"
        self.fail_write = False
        self.fail_sandbox_exec = False
        self.exit_code = None

    def open(self, request, timeout):
        path = urlsplit(request.full_url).path
        method = request.get_method()
        route = f"{method} {path}"
        body = json.loads(request.data) if request.data else None
        self.calls.append(route)
        self.http_calls.append((route, body, timeout))
        self.headers.append(dict(request.header_items()))
        if route in self.errors:
            status, code = self.errors[route]
            error = {"success": False, "error": "Service rejected request", "code": code}
            raise HTTPError(request.full_url, status, "Rejected", {}, BytesIO(json.dumps(error).encode()))
        if route == "POST /api/disks":
            return FakeResponse(201, {"diskId": DISK_ID})
        if route == f"DELETE {DISK_URL}":
            return FakeResponse(200, {})
        if route == f"POST {DISK_URL}/exec":
            result = self.run_fixture(body["command"])
            return FakeResponse(200, {
                "exitCode": result.exit_code, "stdout": result.stdout, "stderr": result.stderr,
                "timing": {},
            })
        if route == "POST /api/sandboxes":
            return FakeResponse(202, {"sandbox_id": SID, "status": self.status})
        if route == f"GET {SANDBOX_URL}":
            self.status = {"pending": "running", "stopping": "stopped"}[self.status]
            return FakeResponse(200, {"sandbox_id": SID, "status": self.status})
        if route == f"GET {SANDBOX_URL}/network":
            return FakeResponse(200, self.policy)
        if route == f"POST {SANDBOX_URL}/stop":
            self.status = "stopping"
            return FakeResponse(202, {"sandbox_id": SID, "status": self.status})
        if route == f"DELETE {SANDBOX_URL}":
            return FakeResponse(204, {})
        raise AssertionError(f"Unexpected fake route: {route}")

    def get_disk(self, disk_id):
        self.calls.append(f"get_disk {disk_id}")
        return self

    def put_object(self, key, content, *, content_type):
        self.calls.append(f"put {key}")
        assert content_type == "application/octet-stream"
        if self.fail_write:
            raise RuntimeError("Fixture upload failed")
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def list_objects_pages(self, prefix, *, recursive):
        self.calls.append(f"list {prefix}")
        assert recursive and prefix == "home/"
        # Return two or more pages whenever multiple regular files exist.
        for path in sorted((self.root / prefix).rglob("*")):
            if path.is_file():
                obj = SimpleNamespace(key=path.relative_to(self.root).as_posix())
                yield SimpleNamespace(objects=[obj])

    def get_object(self, key):
        self.calls.append(f"read {key}")
        return (self.root / key).read_bytes()

    def get_sandbox(self, sandbox_id):
        self.calls.append(f"get_sandbox {sandbox_id}")
        return self

    def exec(self, command, *, cwd, timeout_seconds):
        self.calls.append("sandbox.exec")
        assert cwd == "/mnt/archil" and timeout_seconds == 60
        if self.fail_sandbox_exec:
            raise RuntimeError("Fixture execution failed")
        return self.run_fixture(command)

    def run_fixture(self, command):
        python, isolated, execute, script, sample = shlex.split(command)
        assert (python, isolated, execute) == ("python3", "-I", "-c")
        result = subprocess.run(
            [sys.executable, isolated, execute, script, sample], cwd=self.root, env={},
            timeout=5, capture_output=True, text=True, check=False,
        )
        exit_code = self.exit_code if self.exit_code is not None else result.returncode
        return SimpleNamespace(exit_code=exit_code, stdout=result.stdout, stderr=result.stderr)


class ArchilBackendTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fake = FakeArchil(self.root)
        self.api_key = uuid4().hex
        self.control = ControlPlane(REGION, self.api_key, opener=self.fake)
        self.sleep = patch("pkg_detonate.archil_backend.sleep")
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def backend(self, name):
        return ArchilBackend(name, self.control, self.fake)

    def calls_without_reads(self):
        return [call for call in self.fake.calls if not call.startswith("read ")]

    def test_exec_uses_default_deny_and_diffs_the_fixture(self):
        report = audit_package(self.backend("archil-exec"), Sample.STARTUP)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["risk"], "high")
        self.assertEqual(self.calls_without_reads(), [
            "POST /api/disks", f"get_disk {DISK_ID}",
            f"put {CANARY_PATH}", f"put {STARTUP_PATH}", f"put {manifest_path('startup')}",
            "list home/", f"POST {DISK_URL}/exec", "list home/", f"DELETE {DISK_URL}",
        ])
        startup = next(change for change in report["changes"] if change["path"] == STARTUP_PATH)
        self.assertEqual(startup["added_lines"], ["export PKG_DETONATE_DEMO=1"])
        _, body, timeout = self.fake.http_calls[1]
        self.assertEqual(body["network"], {"egress": {"default": "deny", "allow": []}})
        self.assertEqual(body["baseImage"], "python:3.13")
        self.assertEqual(timeout, 360)
        self.assertEqual(self.fake.headers[0]["Authorization"], f"Bearer {self.api_key}")

    def test_sandbox_waits_verifies_egress_and_flushes_before_the_diff(self):
        report = audit_package(self.backend("archil-sandbox"), Sample.COPY_CANARY)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["search"]["copied_paths"], [COPY_PATH])
        self.assertEqual(report["execution"]["network_attempts"], [
            {"host": "192.0.2.1", "port": 443, "transport": "tcp", "outcome": "recorded_only"},
        ])
        canary = (self.root / CANARY_PATH).read_text().strip()
        self.assertNotIn(canary, json.dumps(report))
        self.assertEqual(self.calls_without_reads(), [
            "POST /api/disks", f"get_disk {DISK_ID}",
            f"put {CANARY_PATH}", f"put {STARTUP_PATH}", f"put {manifest_path('copy_canary')}",
            "list home/", "POST /api/sandboxes", f"GET {SANDBOX_URL}",
            f"GET {SANDBOX_URL}/network", f"get_sandbox {SID}", "sandbox.exec",
            f"POST {SANDBOX_URL}/stop", f"GET {SANDBOX_URL}", "list home/",
            f"DELETE {SANDBOX_URL}", f"DELETE {DISK_URL}",
        ])
        _, body, _ = self.fake.http_calls[1]
        self.assertEqual(body["mounts"], [{"disk_id": DISK_ID, "path": "/mnt/archil"}])
        self.assertEqual(body["base_image"], "python:3.13")
        self.assertEqual(body["max_ttl_seconds"], 300)
        self.assertNotIn("network", body)

    def test_free_exec_403_aborts_without_a_second_execution(self):
        self.fake.errors[f"POST {DISK_URL}/exec"] = (403, "network_plan_required")
        with self.assertRaisesRegex(NetworkPlanRequiredError, "HTTP 403"):
            audit_package(self.backend("archil-exec"), Sample.POLITE)
        self.assertEqual([route for route, _, _ in self.fake.http_calls], [
            "POST /api/disks", f"POST {DISK_URL}/exec", f"DELETE {DISK_URL}",
        ])
        self.assertEqual(self.fake.calls.count("list home/"), 1)

    def test_other_403_keeps_its_service_code(self):
        self.fake.errors[f"POST {DISK_URL}/exec"] = (403, "forbidden")
        with self.assertRaises(ControlError) as caught:
            audit_package(self.backend("archil-exec"), Sample.POLITE)
        self.assertEqual((caught.exception.status, caught.exception.code), (403, "forbidden"))
        self.assertEqual(self.fake.calls[-1], f"DELETE {DISK_URL}")

    def test_sandbox_without_deny_never_runs(self):
        self.fake.policy = {}
        with self.assertRaisesRegex(RuntimeError, "no default-deny egress"):
            audit_package(self.backend("archil-sandbox"), Sample.POLITE)
        self.assertNotIn("sandbox.exec", self.fake.calls)
        self.assertEqual(self.fake.calls[-4:], [
            f"POST {SANDBOX_URL}/stop", f"GET {SANDBOX_URL}", f"DELETE {SANDBOX_URL}",
            f"DELETE {DISK_URL}",
        ])

    def test_unrecognized_egress_shape_stops(self):
        self.fake.policy = {"egress": {"default": "unrecognized"}}
        with self.assertRaisesRegex(NotImplementedError, "Unknown"):
            audit_package(self.backend("archil-sandbox"), Sample.POLITE)
        self.assertNotIn("sandbox.exec", self.fake.calls)
        self.assertEqual(self.fake.calls[-1], f"DELETE {DISK_URL}")

    def test_sandbox_execution_failure_still_cleans_up(self):
        self.fake.fail_sandbox_exec = True
        with self.assertRaisesRegex(RuntimeError, "Fixture execution failed"):
            audit_package(self.backend("archil-sandbox"), Sample.POLITE)
        self.assertEqual(self.fake.calls[-5:], [
            "sandbox.exec", f"POST {SANDBOX_URL}/stop", f"GET {SANDBOX_URL}",
            f"DELETE {SANDBOX_URL}", f"DELETE {DISK_URL}",
        ])

    def test_cleanup_attempts_disk_deletion_after_sandbox_stop_and_delete_errors(self):
        self.fake.fail_sandbox_exec = True
        self.fake.errors[f"POST {SANDBOX_URL}/stop"] = (503, "unavailable")
        self.fake.errors[f"DELETE {SANDBOX_URL}"] = (409, "conflict")
        with self.assertRaisesRegex(RuntimeError, r"Fixture execution failed.*HTTP 503.*HTTP 409"):
            audit_package(self.backend("archil-sandbox"), Sample.POLITE)
        self.assertEqual(self.fake.calls[-4:], [
            "sandbox.exec", f"POST {SANDBOX_URL}/stop", f"DELETE {SANDBOX_URL}", f"DELETE {DISK_URL}",
        ])

    def test_upload_failure_deletes_the_disk_before_execution(self):
        self.fake.fail_write = True
        with self.assertRaisesRegex(RuntimeError, "Fixture upload failed"):
            audit_package(self.backend("archil-exec"), Sample.POLITE)
        self.assertEqual([route for route, _, _ in self.fake.http_calls], [
            "POST /api/disks", f"DELETE {DISK_URL}",
        ])

    def test_nonzero_process_exit_marks_report_incomplete(self):
        self.fake.exit_code = 7
        report = audit_package(self.backend("archil-exec"), Sample.POLITE)
        self.assertEqual((report["status"], report["risk"]), ("incomplete", "unknown"))
        self.assertEqual(report["execution"]["exit_code"], 7)
        self.assertEqual(self.fake.calls.count("list home/"), 2)
        self.assertEqual(self.fake.calls[-1], f"DELETE {DISK_URL}")

    def test_unsupported_branch_stops_without_a_service_call(self):
        point = Checkpoint(Volume(DISK_ID), "before")
        with self.assertRaises(NotImplementedError):
            self.backend("archil-exec").branch(point, "audit")
        self.assertEqual(self.fake.calls, [])

    def test_cli_selects_the_archil_backend_and_uses_environment(self):
        output = StringIO()
        environment = {"ARCHIL_API_KEY": self.api_key, "ARCHIL_REGION": REGION}
        with patch.dict("os.environ", environment, clear=True), patch.dict(sys.modules, {"archil": self.fake}):
            with patch("pkg_detonate.archil_backend.build_opener", return_value=self.fake):
                with redirect_stdout(output):
                    code = main(["run", str(SAMPLES_DIR / "polite"), "--backend", "archil-exec",
                                 "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["backend"], "archil-exec")
        self.assertEqual(self.fake.headers[0]["Authorization"], f"Bearer {self.api_key}")

    def test_missing_environment_stops_before_loading_the_sdk(self):
        errors = StringIO()
        with patch.dict("os.environ", clear=True), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as caught:
                main(["run", str(SAMPLES_DIR / "polite"), "--backend", "archil-sandbox"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("ARCHIL_API_KEY and ARCHIL_REGION", errors.getvalue())
        self.assertEqual(self.fake.calls, [])
