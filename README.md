# pkg_detonate

An offline-first package behavior audit demo for the Archil Holiday Hackathon.

## What it does

Run one of three bundled fixtures and get a before-and-after file diff, a
synthetic key search, and findings about the behavior the fixture demonstrated.

| Fixture | Expected result |
| --- | --- |
| `polite` | Adds an install record inside its own package directory. |
| `startup` | Changes a synthetic shell startup file and adds an inert autostart entry. |
| `copy_canary` | Copies a synthetic key and records a simulated connection attempt. |

## Why

An install that exits successfully can still change files outside its package
directory. The report connects each finding to the changed path or recorded
event so a reviewer can see what happened.

## How it uses Archil

The Archil backends create a fresh, managed disk and stage a fixture manifest,
a synthetic startup file, and a generated canary in a synthetic `home/` tree.
The audit reads that tree over the Archil object API before and after execution,
compares the file contents locally, and searches the second snapshot for copies
of the canary.

- **`archil-exec`** runs the fixed fixture in a one-shot microVM with the audit
  disk mounted. It sends an explicit default-deny egress policy with an empty
  allowlist. Archil requires Developer or above for this policy. The program
  stops on Free's HTTP 403 `network_plan_required` and reports the rejection.
  [Serverless execution](https://docs.archil.com/compute/serverless-execution#restricting-network-access)
- **`archil-sandbox`** attaches the audit disk to a persistent sandbox. It uses
  the Free plan's managed policy and checks for default-deny egress before
  running the fixture. Free still permits listed package registries, Git hosts,
  container registries, OS mirrors, and model APIs. A newly created paid sandbox
  with unrestricted egress fails this check. The program stops the sandbox to
  flush the mounted disk before taking the final snapshot.
  [Persistent sandboxes](https://docs.archil.com/compute/sandboxes/introduction#attaching-an-archil-disk)
  [Sandbox firewall](https://docs.archil.com/compute/sandboxes/firewall#free-plan-allowlist)

Cleanup attempts to delete the sandbox when one was created, then deletes the
dedicated audit disk. The fake backend uses temporary local copies and requires
only Python's standard library.

## Quickstart (no account, fake backend)

Run these commands from the repository root with Python 3.10 or later.

```sh
python3 -m pkg_detonate run pkg_detonate/samples/polite --backend fake
python3 -m pkg_detonate run pkg_detonate/samples/startup --backend fake --format json
./demo/run_demo.sh --backend fake
python3 -m unittest discover
```

`fake` is the default backend. The earlier `--fake` flag also works.

## Run on Archil

Install the optional Python SDK. Set `ARCHIL_API_KEY` to an existing key and
`ARCHIL_REGION` to the AWS region where it was issued
(`aws-us-east-1`, `aws-us-west-2`, or `aws-eu-west-1`).
The Archil Console's API Keys page is the documented source for a key.
[Archil quickstart](https://docs.archil.com/getting-started/quickstart#create-an-api-key)

```sh
python3 -m pip install '.[archil]'
python3 -m pkg_detonate run pkg_detonate/samples/copy_canary --backend archil-sandbox
python3 -m pkg_detonate run pkg_detonate/samples/startup --backend archil-exec
```

These commands use real Archil resources when given credentials. Both adapters
were tested with fake SDK and HTTP responses. Live runs are unverified.

## MCP tool

The `pkg_detonate.mcp_tool.detonate_package` function can be registered by an
MCP host as a tool handler. The repository includes the callable handler. It
accepts one `package` argument, always uses the fake backend, and returns the
same structured report as the CLI's JSON mode.

```python
from pkg_detonate.mcp_tool import detonate_package

report = detonate_package(package="startup")
```

Tool arguments are an object such as `{"package": "startup"}`.

## Output format

Markdown is the default. Use `--format json` for a machine-readable report
with `schema_version`, `package`, `backend`, `status`, `risk`, `execution`,
`search`, `changes`, and `findings`. File changes include paths, change types,
and line evidence for available text. Risk values are `none`, `medium`,
`high`, and `unknown`. An incomplete audit can still have findings.

The CLI exits with 0 for a completed audit, 1 for an incomplete report, and 2
for rejected arguments or a reported backend error. A completed audit can
contain high-risk findings.

## Safety

The CLI accepts only the three bundled fixture directories. Each operation
uses relative paths under a synthetic `home/` on a disposable disk. The demo
key begins with `DEMO_ONLY_CANARY_`; its value is masked in report output.

The simulated connection to `192.0.2.1:443` produces a `recorded_only` event.
The fixtures make no socket calls or package manager requests. Archil
credentials are consumed by the client and stay outside the fixture process.

## Limitations

The Archil adapter compares application snapshots of file contents on an idle,
dedicated disk. Native checkpoint creation requires a mounted disk in the
documented CLI workflow. Native checkpoint and branch operations are outside
this adapter's workflow. The audit covers files under the synthetic home,
and does not inspect VM memory or traffic. The Free sandbox path relies on
Archil's managed egress policy. A failed cleanup or an interrupted create can
leave resources in the Archil account.
