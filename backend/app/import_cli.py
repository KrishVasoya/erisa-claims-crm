import argparse
from pathlib import Path

from app.database import SessionLocal
from app.importer import import_file


def main():
    parser = argparse.ArgumentParser(description="Import accounts or claims CSV")
    parser.add_argument(
        "file_type", choices=["accounts", "claims", "payments", "activities"]
    )
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    with SessionLocal() as session:
        run = import_file(
            session, args.file_type, args.path.name, args.path.read_bytes()
        )
        print(
            f"{run.status}: rows={run.total} accepted={run.accepted} duplicates={run.duplicates} rejected={run.rejected} conflicts={run.conflicts} warnings={run.warnings}"
        )
        if run.error:
            print(run.error)
        if run.status != "completed":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
