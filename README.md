# pkg-detonate
An install can succeed while rewriting startup files. Review before-and-after diffs from bundled fixtures.
On Archil, the adapter uses a disposable disk and runs the fixture in a microVM or sandbox.

**Verified on Archil with `archil-exec`.** All three bundled fixtures ran end to end in one-shot microVMs on a live Archil account (see the run record below). On the same account the `archil-sandbox` adapter refused to run, because a new paid sandbox did not report default-deny egress. Both Archil adapters (`archil-exec` and `archil-sandbox`) also have offline tests with fake SDK and HTTP responses. Start with the local `fake` backend if you have no Archil key yet.

**Scope today:** the CLI audits only the three bundled, harmless fixtures (`startup`, `polite`, `copy_canary`). Auditing an arbitrary package is the next step, not a current feature.

## What it does

pkg-detonate answers a pre-install question with a concrete example. What files did this fixture change during this run?

The audit collects file contents before and after execution, searches the second snapshot for a synthetic key (a generated canary that the audit itself plants under `home/`), and reports findings with changed paths or recorded events.

| Finding | What to inspect |
| --- | --- |
| Startup changes | The diff for a shell startup file or autostart entry. |
| Canary copying | The destination of a copy of the synthetic key. |
| Recorded connection attempt | The event the fixture records for the destination it tried to reach. The bundled fixture records the attempt without opening a connection. |
| Unexpected writes | Changed files outside the fixture's package directory. |

## Why

An install can exit successfully and still change files outside its package directory. A developer can review the Markdown report and its evidence. An agent can call `detonate_package` and use the same report structure as the CLI's JSON mode.

| Result | Next step |
| --- | --- |
| The audit is incomplete or blocked. | Resolve the execution problem before drawing conclusions about the fixture. |
| The audit completes with findings. | Inspect the affected paths or events and decide whether the behavior is expected. |
| The audit completes with `risk: none`. | Review which behavior the run exercised and which files the audit observed. |

## How it uses Archil

1. Create a fresh, managed disk and stage the fixture manifest, a synthetic shell startup file, and a generated canary under `home/`.
2. Read the contents of `home/` through the Archil object API to capture the baseline.
3. Run the bundled fixture with the selected backend. The sandbox backend stops the sandbox to flush the mounted disk before the final read.
4. Read `home/` again through the object API. Compare file contents locally and search the final snapshot for copies of the canary.

| Backend | Execution and egress |
| --- | --- |
| `fake` | Replays the fixture with temporary local copies using Python's standard library. |
| `archil-exec` | Runs the fixture in a one-shot microVM with the audit disk mounted. It requests default-deny egress with an empty allowlist, which requires Developer or above. The adapter reports Free's HTTP 403 `network_plan_required` rejection before the fixture runs. [Serverless execution](https://docs.archil.com/compute/serverless-execution#restricting-network-access) |
| `archil-sandbox` | Attaches the disk to a persistent sandbox and checks for default-deny egress before running the fixture. Free's managed policy permits listed package registries, Git hosts, container registries, OS mirrors, and model APIs. A newly created paid sandbox with unrestricted egress fails the check. [Persistent sandboxes](https://docs.archil.com/compute/sandboxes/introduction#attaching-an-archil-disk) · [Sandbox firewall](https://docs.archil.com/compute/sandboxes/firewall#free-plan-allowlist) |

Cleanup tries to delete the sandbox (if one was created) and then the dedicated disk. If either delete fails, the CLI reports the error, and the resource may remain in your account.

## Quickstart (no account, fake backend)

Run from the repository root with Python 3.10 or later.

```sh
python3 -m pkg_detonate run pkg_detonate/samples/startup --backend fake
python3 -m pkg_detonate run pkg_detonate/samples/polite --backend fake
python3 -m pkg_detonate run pkg_detonate/samples/copy_canary --backend fake
```

| Fixture | Expected result |
| --- | --- |
| `startup` | Changes a synthetic shell startup file and adds an inert autostart entry. |
| `polite` | Adds an install record inside its own package directory and produces no findings. |
| `copy_canary` | Copies a synthetic key and records a simulated connection attempt to `192.0.2.1:443`. |

`fake` is the default backend. The `--fake` flag is also accepted. To replay the demo, view a JSON report, and run the unit tests:

```sh
./demo/run_demo.sh --backend fake
python3 -m pkg_detonate run pkg_detonate/samples/startup --backend fake --format json
python3 -m unittest discover
```

The local suite runs 19 tests as counted by `unittest discover`. It covers local reports and Archil adapter behavior with fake SDK and HTTP responses.

## Run on Archil

Install the optional SDK. Set `ARCHIL_API_KEY` to an existing key and `ARCHIL_REGION` to the AWS region where it was issued (`aws-us-east-1`, `aws-us-west-2`, or `aws-eu-west-1`). The API Keys page in the Archil Console is the documented source for a key. [Archil quickstart](https://docs.archil.com/getting-started/quickstart#create-an-api-key)

```sh
python3 -m pip install '.[archil]'
export ARCHIL_API_KEY=...        # your key; never commit it
export ARCHIL_REGION=aws-us-east-1
```

| Your Archil plan | Backend to use |
| --- | --- |
| Developer or above | `archil-exec` (verified end to end, see the run record). |
| Free | `archil-exec` is rejected with HTTP 403 `network_plan_required`. Use `archil-sandbox`, which runs only if the sandbox reports a default-deny egress policy. Archil documents Free sandboxes as deny-by-default with an allowlist; this path was not run live here. |

Choose one backend for the bundled fixture you want to review. `archil-exec` is the verified path; `archil-sandbox` runs only when the sandbox reports default-deny egress.

```sh
python3 -m pkg_detonate run pkg_detonate/samples/startup --backend archil-exec
```

```sh
python3 -m pkg_detonate run pkg_detonate/samples/copy_canary --backend archil-sandbox
```

`archil-exec` attaches an explicit `default: deny` egress policy to each one-shot run. `archil-sandbox` refuses to run the fixture unless the sandbox reports a default-deny egress policy.

### Archil run record

Live run on 2026-12-15 (UTC) at revision `f7f84cf`, Archil Developer plan, region `aws-us-east-1`, Python SDK `archil` 0.28.0. Each run created a disposable disk, took an object API snapshot, ran the fixture in a one-shot microVM with egress `default: deny`, took a second snapshot, compared them locally, and deleted the disk. No disks or sandboxes were left afterwards.

| Fixture | Command | Exit | Risk | Findings |
| --- | --- | --- | --- | --- |
| `startup` | `run pkg_detonate/samples/startup --backend archil-exec` | 0 | High | `home/.bashrc` modified; autostart entry added |
| `copy_canary` | `run pkg_detonate/samples/copy_canary --backend archil-exec` | 0 | High | synthetic key copied to `home/tmp/key-copy.txt`; connection attempt `192.0.2.1:443` recorded |
| `polite` | `run pkg_detonate/samples/polite --backend archil-exec` | 0 | none (printed as “No findings”) | only its own `installed.json` |

The same `copy_canary` run with `--backend archil-sandbox` stopped before the fixture ran: the sandbox did not report a default-deny egress policy on this plan, so the adapter refused (exit 2). That refusal is the intended behavior: the adapter never runs a fixture without default-deny egress. On a paid plan, use `archil-exec` instead.

The `copy_canary` report as printed:

```text
# Package audit — copy_canary

- Risk **High**
- Execution archil-exec / complete / exit code 0
- Canary search `completed`

## File changes between snapshots

- `home/packages/copy_canary/installed.json` added (+1 lines / -0 lines)
- 🔴 `home/tmp/key-copy.txt` added (+1 lines / -0 lines)
  - Added `[DEMO_CANARY]`

## Findings

- 🔴 Synthetic key copied `home/tmp/key-copy.txt`
- Outbound connection attempt `192.0.2.1:443` (recorded only)
```

<details>
<summary>Full output of the other runs</summary>

`python3 -m pkg_detonate run pkg_detonate/samples/startup --backend archil-exec`

```text
# Package audit — startup

- Risk **High**
- Execution archil-exec / complete / exit code 0
- Canary search `completed`

## File changes between snapshots

- 🔴 `home/.bashrc` modified (+1 lines / -0 lines)
  - Added `export PKG_DETONATE_DEMO=1`
- 🔴 `home/.config/autostart/pkg-detonate-demo.desktop` added (+4 lines / -0 lines)
  - Added `[Desktop Entry]`
  - Added `Type=Application`
  - Added `Name=Package audit demo`
  - Added `Exec=/bin/true`
- `home/packages/startup/installed.json` added (+1 lines / -0 lines)

## Findings

- 🔴 Shell startup file changed `home/.bashrc`
- 🔴 Autostart configuration changed `home/.config/autostart/pkg-detonate-demo.desktop`
```

`python3 -m pkg_detonate run pkg_detonate/samples/polite --backend archil-exec`

```text
# Package audit — polite

- Risk **No findings**
- Execution archil-exec / complete / exit code 0
- Canary search `completed`

## File changes between snapshots

- `home/packages/polite/installed.json` added (+1 lines / -0 lines)

## Findings

- No findings
```

`python3 -m pkg_detonate run pkg_detonate/samples/copy_canary --backend archil-sandbox`

```text
usage: python3 -m pkg_detonate [-h] {run} ...
python3 -m pkg_detonate: error: The sandbox has no default-deny egress policy. The fixture did not run.
```

</details>

## MCP tool

An MCP host can register the callable handler `pkg_detonate.mcp_tool.detonate_package`. The handler accepts one `package` argument (`startup`, `polite`, or `copy_canary`), always uses `fake`, and returns the same structured report as the CLI's JSON mode.

Tool arguments are an object such as `{"package": "startup"}`. Call the handler directly from the repository root to try it without an MCP host.

```sh
python3 - <<'PY'
import json
from pkg_detonate.mcp_tool import detonate_package

report = detonate_package(package="startup")
print(json.dumps(report, indent=2))
PY
```

Check `backend` and `status`, then inspect `risk`, `findings`, and the supporting evidence before making an installation decision.

## Output format

Markdown is the default and shows findings alongside changed paths and available text evidence. Use `--format json` for these top-level fields.

| Field | Report information |
| --- | --- |
| `schema_version` | Report format version. |
| `package` | Bundled fixture name. |
| `backend` | Backend used for the run. |
| `status` | `complete` or `incomplete`. |
| `risk` | `none`, `medium`, `high`, or `unknown`. |
| `execution` | Fixture exit code, output streams, and recorded attempts. |
| `search` | Search stop reason and paths containing copies of the canary. |
| `changes` | Changed paths, change types, and line evidence for available text. |
| `findings` | Finding codes, risk levels, and associated paths or events. |

The local `startup` run reported `backend: fake`, `status: complete`, and `risk: high`. Its findings pointed to `home/.bashrc` and `home/.config/autostart/pkg-detonate-demo.desktop`.

| CLI exit code | Interpretation |
| --- | --- |
| `0` | The audit completed. Findings can still be present. |
| `1` | The CLI produced an incomplete report, which can still contain findings. |
| `2` | The CLI rejected arguments or reported a backend error. |

## Safety

The CLI accepts only the three bundled fixture directories. Their fixed actions use relative paths under a synthetic `home/`. The generated key starts with `DEMO_ONLY_CANARY_`, and its value appears as `[DEMO_CANARY]` in report evidence.

The simulated connection to `192.0.2.1:443` produces a `recorded_only` event. The fixtures make no socket calls or package manager requests. The Archil client consumes the backend credentials outside the fixture process.

## Limitations

- The supported targets are the three bundled fixtures. The fake backend demonstrates the reporting workflow with temporary local copies.
- The Archil adapter reads application snapshots from an idle, dedicated disk. Native checkpoints and branches are outside this workflow. The documented CLI workflow for native checkpoint creation requires a mounted disk.
- Snapshots cover file contents under the synthetic `home/` tree. Memory, traffic, and changes reversed before the final snapshot are outside that evidence.
- Free sandbox execution relies on Archil's managed egress policy. A failed cleanup or an interrupted create can leave resources in the Archil account.
