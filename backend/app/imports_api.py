"""Authenticated, bounded CSV uploads using the shared recurring importer."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile

from app.auth import get_current_user, get_db
from app.config import settings
from app.importer import HEADERS, import_file
from app.models import ImportRow, ImportRun, User

router = APIRouter(prefix="/imports", tags=["imports"])


class Issue(BaseModel):
    row_number: int
    outcome: str
    issues: list[str]


class RunSummary(BaseModel):
    id: UUID
    file_type: str
    filename: str
    status: str
    started_at: datetime
    analyst: Optional[str]  # noqa: UP045
    total: int
    accepted: int
    duplicates: int
    rejected: int
    conflicts: int
    warnings: int


class ImportResult(RunSummary):
    issues: list[Issue]
    error: Optional[str]  # noqa: UP045


def summary(run: ImportRun, analyst: Optional[str]) -> RunSummary:  # noqa: UP045
    return RunSummary(
        id=run.id,
        file_type=run.file_type,
        filename=safe_filename(run.filename),
        status=run.status,
        started_at=run.started_at,
        analyst=analyst,
        total=run.total,
        accepted=run.accepted,
        duplicates=run.duplicates,
        rejected=run.rejected,
        conflicts=run.conflicts,
        warnings=run.warnings,
    )


def safe_filename(filename: str) -> str:
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    return re.sub(r"[^A-Za-z0-9._-]", "_", basename)[:128] or "upload.csv"


@router.get("", response_model=list[RunSummary])
def recent(user: User = Depends(get_current_user), db: Session = Depends(get_db)):  # noqa: B008
    rows = db.execute(
        select(ImportRun, User.display_name)
        .outerjoin(User, ImportRun.actor_user_id == User.id)
        .order_by(ImportRun.started_at.desc(), ImportRun.id.desc())
        .limit(50)
    ).all()
    return [summary(run, analyst) for run, analyst in rows]


@router.post(
    "",
    response_model=ImportResult,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file_type", "file"],
                        "properties": {
                            "file_type": {
                                "type": "string",
                                "enum": [
                                    "accounts",
                                    "claims",
                                    "payments",
                                    "activities",
                                ],
                            },
                            "file": {"type": "string", "format": "binary"},
                        },
                    }
                }
            },
        },
    },
)
async def upload(
    request: Request,
    user: User = Depends(get_current_user),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
):
    # Bound the entire multipart body before parsing; multipart overhead is limited too.
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > settings.import_max_bytes + 65536:
            raise HTTPException(413, "Upload is too large")
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        sent = True
        return {"type": "http.request", "body": bytes(body), "more_body": False}

    bounded = Request(request.scope, receive)
    try:
        async with bounded.form(max_files=1, max_fields=4) as form:
            file_type = form.get("file_type")
            file = form.get("file")
            if not isinstance(file_type, str) or file_type not in HEADERS:
                raise HTTPException(400, "Choose a supported file type")
            if not isinstance(file, UploadFile):
                raise HTTPException(400, "Choose a CSV file")
            filename = safe_filename(file.filename or "")
            if not filename.lower().endswith(".csv"):
                raise HTTPException(400, "Choose a CSV file")
            data = await file.read(settings.import_max_bytes + 1)
            if len(data) > settings.import_max_bytes:
                raise HTTPException(413, "Upload is too large")
            if not data.strip():
                raise HTTPException(400, "The CSV file is empty")
            run = import_file(db, file_type, filename, data, actor_user_id=user.id)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        # Do not expose parser or database details to clients.
        db.rollback()
        raise HTTPException(400, "Unable to process the upload") from None
    issues = []
    for row in db.scalars(
        select(ImportRow)
        .where(ImportRow.run_id == run.id)
        .order_by(ImportRow.row_number)
    ):
        descriptions = json.loads(row.issues)
        if descriptions:
            # The importer currently emits only controlled descriptions. Avoid exposing
            # unexpected values if a future parser starts including source content.
            safe = [
                x
                for x in descriptions
                if x in SAFE_ISSUES
                or re.fullmatch(
                    r"[a-z_]+: (?:required|invalid date|invalid currency|invalid source timestamp|unknown account|unresolved claim)",
                    x,
                )
            ]
            issues.append(
                Issue(
                    row_number=row.row_number,
                    outcome=row.outcome,
                    issues=safe or ["Row requires review"],
                )
            )
    safe_error = (
        run.error
        if run.error
        in {
            "Invalid UTF-8",
            "Incompatible CSV headers",
            "Malformed CSV syntax; import stopped",
        }
        else None
    )
    return ImportResult(
        **summary(run, user.display_name).model_dump(), issues=issues, error=safe_error
    )


SAFE_ISSUES = {
    "Invalid column count",
    "account descriptive fields updated; file has no version timestamp",
    "service date after denial date",
    "denial received date missing",
    "denial received date before denial date; deadline requires review",
    "same source timestamp has conflicting facts",
    "claim reference unresolved",
    "payment reference missing",
    "payment reference conflicts with existing facts",
    "possible duplicate activity in a different source file; review required",
}
