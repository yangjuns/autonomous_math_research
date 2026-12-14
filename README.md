# Local mathematics lab

The lab studies P vs NP through automated research campaigns. Hosted agents propose, challenge and repair arguments. A local controller checks SAT witnesses and Lean proofs, saves evidence and enforces spending limits. Start with the offline SAT pilot or preview a campaign without spending money.

## Documentation

Run commands from the repository root.

- The [campaign guide](docs/RESEARCH.md) covers objectives, approval, recovery and progress reporting. See [offline exercises](docs/RESEARCH.md#offline-pilot-and-lab-operations) for the tool library, discovery, evaluator and owner decisions.
- [Proof verification](docs/VERIFIER.md) covers Lean submissions, replay and live calibration.
- [Backup and restore](docs/BACKUP.md) explains how to check protection and recover a private lab.
- [Roadmap](docs/ROADMAP.md) tracks milestones, evidence and the next experiment. Evidence links under `.lab/` require local trial records.
- [Design](docs/DESIGN.md) explains the research loop, mathematical goals and acceptance tests.

## Run locally

Use Linux x86-64 with Python 3.14, curl, OpenSSL 3, prlimit, Bubblewrap and unprivileged user namespaces. The sandbox expects /usr/bin/python3 and a merged /usr filesystem. No Python packages are needed. Lean is installed in this workspace. On a fresh checkout, run `python3 install_lean.py` once for the formal tests. The installer checks the archive against the SHA-256 recorded from the initial download.

```sh
python3 -m unittest -v
python3 -m lab --root .lab/trial seed
python3 -m lab --root .lab/trial run
```

The default root is `.lab`. Use a fresh root for another run. Repeating seed and run in a completed root preserves the existing results. Each root contains lab.db, immutable JSON objects and a regenerated note.md. Use `python3 -m lab report` to rebuild the default note.

For the restart exercise, replace the run command with three invocations of `step`, then invoke `run` in a fresh process. After step three, the candidate is stored and the width-four claim is open. Replay checks every path and every assignment of every fixed set through the stated height. Only this check can refute the pilot claim. The repair remains open. The width-three argument and reviewer notes are scripted examples.

## Autonomous research

Start by inspecting a plan. This command makes no model calls and grants zero spending.

```sh
python3 -m lab --root .lab/campaign research-plan research.sat.json reviewer.gemini.json --rounds 2 --cap-nusd 0
```

See the [campaign guide](docs/RESEARCH.md) for approval, agent visibility, proof requirements, recovery and the two objective formats. Only `research --approve-plan DIGEST` dispatches research agents. Use `research-status DIGEST` to inspect the saved decisions without credentials. The separate `review` command runs verifier calibration.
