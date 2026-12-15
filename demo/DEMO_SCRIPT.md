# pkg-detonate demo

**82 seconds.** Record from the repository root with a large terminal font. Use
the output of `./demo/run_demo.sh --backend fake` for the three terminal
sections. Keep **LOCAL SIMULATION · FAKE BACKEND** on screen wherever local
results are shown, and use the recorded output as printed.

For the closing shot, run the standalone `startup` command from the README
Quickstart and immediately print its shell exit code with
`printf 'CLI exit code: %s\n' "$?"`. For the MCP shot, use the Quickstart JSON
command and the tool arguments shown below.

| Time | On screen | Caption | Narration |
| --- | --- | --- | --- |
| 0–8 s | Open on `home/.bashrc` in the actual report under `=== Startup file changes ===`. Frame the added line. | What did this install change? | “An install can reach beyond its own folder. Here's a harmless fixture that changes a shell startup file.” |
| 8–20 s | Show the `pkg-detonate` title and run `./demo/run_demo.sh --backend fake`. Under `=== Startup file changes ===`, frame the added `.bashrc` line, the inert autostart entry, and the findings for those paths. | Match the diff to the findings. | “I'm running pkg-detonate locally with no account. The report links both startup findings to the files that changed.” |
| 20–31 s | Move to `=== Polite install ===`. Frame `home/packages/polite/installed.json` and the No findings result. | One install record. No findings. | “The polite fixture writes an install record inside its own directory. The audit finds nothing to flag.” |
| 31–43 s | Move to `=== Synthetic key copy ===`. Zoom in on `home/tmp/key-copy.txt`, `[DEMO_CANARY]`, and the `192.0.2.1:443` event marked `recorded only`. | Masked canary. Simulated connection. | “The third fixture copies a synthetic key. The report finds the copy and masks the value. The connection attempt is a simulation.” |
| 43–61 s | Show a diagram labeled **ARCHIL · LIVE RUN PENDING**. Follow a disposable disk through a baseline object API snapshot, fixture execution, a second object API snapshot, and a local diff. Label the execution options **One-shot microVM · explicit deny policy** and **Persistent sandbox · managed egress on Free**. | Archil disk and compute. Local snapshot diff. | “On Archil, the adapter stages the fixture on a disposable disk. It runs in a one-shot microVM or persistent sandbox, then compares before-and-after object snapshots locally. Live verification is pending.” |
| 61–74 s | Show `detonate_package` with `{"package": "startup"}` labeled **MCP tool input** beside the captured CLI JSON labeled **CLI output**. Highlight `backend`, `status`, `risk`, and `findings`. | Check completion, then review the findings. | “An agent can call detonate_package for the same report structure. Check which backend ran, whether it completed, and what it found.” |
| 74–82 s | Show the standalone startup report with findings and its captured `CLI exit code: 0`. End on the README Quickstart. | Exit 0 means the audit completed. | “This audit finished and still flagged two changes. Try the bundled fixtures and review what changed.” |

## Live Archil footage for 43–61 s

{{ARCHIL_SCENE}}

Use the pending diagram until a live audit completes. For a completed run,
replace only that scene with the footage below and use the same run for the
README record.

| On screen | Caption | Narration |
| --- | --- | --- |
| Show the actual command, selected backend, effective egress policy, and captured report. Highlight the file diff and the observed completion result. | Recorded Archil run · filesystem evidence | “This run used the Archil backend and policy shown here. The adapter read the disk before and after the fixture ran. The report shows what changed.” |

If an execution request is rejected or the audit is incomplete, keep the
pending scene. Report the observed outcome in the README run record.
