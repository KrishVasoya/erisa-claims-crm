from pathlib import Path

from app.database import SessionLocal
from app.importer import import_file


def bootstrap(session, directory):
    runs = []
    for kind in ("accounts", "claims", "payments", "activities"):
        path = Path(directory) / f"{kind}.csv"
        run = import_file(session, kind, path.name, path.read_bytes())
        runs.append(run)
        if run.status != "completed":
            raise RuntimeError(f"{kind} import failed: {run.error}")
    return runs


def main():
    with SessionLocal() as session:
        for run in bootstrap(session, Path(__file__).resolve().parents[2] / "data"):
            print(
                f"{run.file_type}: rows={run.total} accepted={run.accepted} duplicates={run.duplicates} rejected={run.rejected} conflicts={run.conflicts} warnings={run.warnings}"
            )


if __name__ == "__main__":
    main()
