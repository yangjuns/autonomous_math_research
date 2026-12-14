# Automatic research backups

The installed user services capture `.lab/` every two minutes and after the research CLI finishes a campaign. The target is at most five minutes of lost committed work when the host and network are healthy. A stopped WSL instance cannot run timers. The backup processes do not call model providers or pause live research.

## Check protection

From the project directory, run these commands as the user who installed the services.

```sh
python3 backup.py status
systemctl --user list-timers 'math-research*'
journalctl --user -u math-research-capture -u math-research-sync -u math-research-drill -n 30
```

- Look at both ages, pending status, exclusions, errors and the last drill. Times are Unix seconds. Ages start at the earliest database capture. An unchanged rescan advances coverage after matching local content and confirming the snapshot still exists in GCS. A delayed upload cannot make an old capture fresh. Status becomes stale at five minutes and degraded at ten. The progress CLI warns on stderr.
- Start a manual pass with `systemctl --user start math-research-capture.service`. Successful capture triggers the separate uploader. Its one-minute timer retries missed work. A cloud outage leaves local capture running. Each service permits one writer at a time. Check storage space and logs if either fails.
- Run `python3 backup.py drill` for an immediate full GCS restore into temporary private storage. A persistent Sunday 04:00 user timer runs this check weekly. The drill discards the files after checking them. No independent off-host outage alert is configured.

## Restore without overwriting live research

Use a new destination **outside** the live tree. Ensure there is room to expand the archive. The default source is GCS. To recover locally, append `--local` to both commands.

```sh
python3 backup.py list
python3 backup.py restore "$HOME/math-recovered"
```

The listing maps manifest digests to snapshot IDs. For an older generation, add `--id FULL_SNAPSHOT_ID` to restore. Local and cloud IDs can differ. If verification of the latest generation fails, inspect the error and explicitly select an older one.

Restore checks restic data, manifest digest, file inventory and SHA-256 values, SQLite integrity, foreign keys, schema, selected object references and SAT witness replay. It then sets the pause flag in every restored database before publishing the directory. The live tree stays untouched. A successful restore reports file, database and replay counts. This does not run Lean again.

Compare the recovered records to known findings and rebuild a note on a working copy with `python3 -m lab --root "$HOME/math-recovered" report`. **Before switching roots**, stop old controllers and preserve newer stop decisions. Reconcile provider usage since the earliest capture, including calls absent from the recovered ledger. Keep ambiguous charges held. Require explicit approval before resuming paid work. Do not run both copies against one allowance.

### Machine loss

Record the project, bucket, repository prefix, secret name and a copy of the recovery instructions independently. The current deployment uses the configured GCP project, a bucket named `math-research-PROJECT_ID`, prefix `restic` and Secret Manager secret `math-research-restic-password`. The backup identity has bucket object access only. Recovery needs a separate principal authorized to access the secret. An administrator of the same project could gain access to both. Keep the GCP account recovery method independent of this machine.

On a clean Linux host, install restic, obtain the project code including `backup.py` and `lab/replay.py`, and authenticate gcloud with the recovery principal. Put a valid bucket credential at `~/.config/math-research/gcs.json` with mode 0600. It can be newly issued. The original service account key and local restic repository are unnecessary. Run the following with the correct project selected in gcloud and a fresh config directory.

```sh
set -eu
umask 077
project=$(gcloud config get-value project)
dir="$HOME/.config/math-research"
mkdir -p "$dir"
test -s "$dir/gcs.json"
test ! -e "$dir/password"
test ! -e "$dir/backup.json"
gcloud secrets versions access latest --secret=math-research-restic-password \
  --project="$project" --out-file="$dir/password"
python3 - "$project" <<'PY'
import json, sys
from pathlib import Path
project = sys.argv[1]
folder = Path.home() / ".config/math-research"
config = dict(project=project, credentials=str(folder/"gcs.json"),
              remote=f"gs:math-research-{project}:/restic",
              source=str(Path(".lab").resolve()))
(folder/"backup.json").write_text(json.dumps(config))
PY
python3 backup.py restore "$HOME/math-recovered"
```

If the project code is unavailable, use restic directly after retrieving the password. Export `GOOGLE_PROJECT_ID="$project"` and `GOOGLE_APPLICATION_CREDENTIALS="$dir/gcs.json"`. Run `restic -r "gs:math-research-$project:/restic" -p "$dir/password" restore latest --verify --target "$HOME/isolated-recovery"` into a fresh private directory. This yields `manifest.json` and `data/`. Raw restic recovery skips the application checks and pause flag. Keep it isolated from controllers.

## Capture and configuration

[backup.py](../backup.py) stages individual SQLite online backups before copying immutable objects. This includes committed WAL data. Databases have separate capture times. Reports and other mutable files may lag. The versioned manifest records capture times, controller revision and dirty flag, schema hashes, exclusions and per-file sizes and digests. It cannot reconstruct arbitrary uncommitted code outside the selected tree.

- `~/.config/math-research/backup.json` specifies the absolute source, GCS project, credential path, remote repository and optional `reviewed` list of relative paths. Only the configured tree is covered. Private evaluation keys inside it remain private research data. JSON, Markdown, Lean, text, start and checkpoint files are included by default. Inspect other files before adding exact paths to `reviewed`. Review is ongoing for changing logs and archives. Credential scanning is heuristic. Keep credentials and settings outside research roots.
- Links and special files fail capture. Caches, locks, journals and temporary object names are ignored. The prior inventory protects against silently accepting lost objects or roots. Investigate missing files before changing the baseline. Keep previous generations available.
- The two encrypted restic repositories use a random password stored in a private file and escrowed in Secret Manager. The local repository and receipts are under `~/.local/share/math-research/`. On this machine restic is in `~/.local/bin/`. The GCS bucket has public access prevention and uniform bucket-level access enabled.
- Each changed generation is restored and checked locally and again from GCS before confirmation. The uploader uses [restic copy](https://restic.readthedocs.io/en/stable/045_working_with_repos.html#copying-snapshots-between-repositories) with a [GCS repository](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html#google-cloud-storage). It discovers pending generations from local snapshots, checks newest first and persists confirmations atomically. Interrupted confirmations can be retried. Full verification incurs download and request costs.
- `python3 backup.py retention-preview` lists candidate pairs for thinning after 24 hours, keeping hourly points through seven days and daily points through 30 days. It protects unmatched generations, the latest capture, the latest successful drill and manifest digests in the optional state file `pinned.json` (a JSON array). **Deletion is disabled.** Monitor growth and review the preview before enabling any maintenance. Never expire individual restic files with a bucket lifecycle rule.

### Service installation

After configuring both repositories, run `python3 install_backup.py` to install or refresh the timers and campaign notification path. The services refer to this checkout, so rerun the installer after moving it. On a replacement host restore and reconcile first, then set the correct source and review exclusions. To initialize only an absent local repository, run `restic -r "$HOME/.local/share/math-research/repo" -p "$HOME/.config/math-research/password" init`. Preserve the existing remote repository. To stop scheduling, disable the three timers and the path unit with `systemctl --user disable --now math-research-{capture,sync,drill}.timer math-research-capture.path` in Bash.

## Restore test plan and results

Run `python3 -m unittest -v tests.test_backup` with restic installed. The integration test skips if restic is missing. Tests use disposable repositories and never use live credentials.

| Exercise | Pass condition |
|---|---|
| Online SQLite capture | Committed records survive. An open transaction stays out. Corrupt content, missing evidence, links and credentials prevent publication. |
| Outage and interrupted confirmation | Local capture works with the remote unavailable. Retry confirms the existing copy without duplication. Disk failure and disappearing roots leave previous snapshots recoverable. |
| Disaster recovery | Remove the synthetic source and local repository. Recover the latest and an earlier generation from the second repository. Verify the refuted claim, replay the SAT witness, rebuild the note, confirm pause in each root, and reject a wrong password or existing destination. |
| Live drill, 14 December 2026 | A synthetic GCS round trip succeeded. A fresh-state restore of the first real generation matched all non-control rows and non-database files across 11 roots and 1,606 files. All roots were paused. A later GCS restore using the escrowed password recovered 12 roots and replayed 17 witnesses. The backup identity was denied access to the secret. |
| Longer follow-up | During the 24-hour run, measure worst healthy cloud age and outage catch-up time. Repeat on a separate machine quarterly. The initial drills used an empty state directory on this host. |
