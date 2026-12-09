"""Back up everything the estimator stores (database, uploaded documents, settings) into one zip file.

    python scripts/backup_data.py [folder to write the zip to]      default: backups/

To restore: stop the application, replace the estimator_data folder with the zip's contents, start it again.
The zip contains client documents and the AI provider key. Keep it somewhere access-controlled.
"""
import datetime as dt
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "estimator_data"


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"estimator_data_{dt.datetime.now():%Y%m%d_%H%M%S}.zip"
    db = DATA / "estimator.sqlite3"
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if db.exists():   # a consistent copy even while the application is running
            snap = Path(tmp) / db.name
            src, dst = sqlite3.connect(db), sqlite3.connect(snap)
            with dst:
                src.backup(dst)
            src.close(); dst.close()
            z.write(snap, db.name)
        for f in DATA.rglob("*"):
            if f.is_file() and not f.name.startswith(db.name):
                z.write(f, f.relative_to(DATA).as_posix())
    print(f"Backup written: {out} ({out.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
