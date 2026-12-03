"""Logger command for local artifacts and returned Phase 5.13C ZIPs."""
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..config import REPO
from . import trial_import as trials


def import_trials(args, database):
    path = Path(args.source).resolve()
    try:
        if path.is_dir():
            run = trials.comparison(path, args.experiment)
        elif path.suffix.lower() == ".csv":
            run = trials.legacy(path, args.experiment)
        elif path.suffix.lower() == ".zip":
            trials.require(args.verifier, "ZIP import requires --verifier pointing to the trusted transfer kit")
            verifier = Path(args.verifier).resolve(strict=True)
            scratch = REPO / ".tmp"
            scratch.mkdir(exist_ok=True)
            with TemporaryDirectory(prefix="trial-import-", dir=scratch) as temp:
                # Verify the same immutable local copy we fingerprint and parse.
                from shutil import copyfile
                archive = Path(temp) / "results.zip"
                copyfile(path, archive)
                with archive.open("rb") as source:
                    fingerprint = hashlib.file_digest(source, "sha256").hexdigest()
                out = Path(temp) / "verified"
                process = subprocess.run([sys.executable, "-IB", str(verifier), "verify-results", str(archive), str(out)],
                                         capture_output=True, check=False)
                trials.require(process.returncode == 0, f"archive verifier rejected input (exit {process.returncode})")
                run = trials.comparison(out, args.experiment, archive_sha=fingerprint, archive_name=path.name)
        else:
            raise trials.ImportError("expected a simulator CSV, comparison directory, or returned ZIP")
        report = trials.ingest(database, run, args.dry_run)
    except (ValueError, KeyError, TypeError, OverflowError, AttributeError, OSError, sqlite3.Error, csv.Error) as exc:
        print(f"Trial import rejected: {exc}", file=sys.stderr)
        return 1
    if run.manifest:
        report["unattempted_units_in_input"] = run.manifest["counts"]["units"] - len({a.unit["id"] for a in run.attempts})
    print(json.dumps(dict(experiment=run.experiment, source_type=run.source_type, dry_run=args.dry_run, **report)))
    return 0
