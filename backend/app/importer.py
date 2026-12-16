from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.activity_rules import create_activity
from app.claim_rules import ReceiptDateValidity, receipt_date_validity
from app.models import (
    Account,
    Activity,
    Claim,
    ClaimVersion,
    ImportRow,
    ImportRun,
    Payer,
    Payment,
    normalize_claim_number,
    normalize_payer_name,
)
from app.money import dollars_to_cents
from app.payment_rules import (
    PaymentClassification,
    classify_payment,
    normalize_payment_reference,
    resolve_claim,
)

HEADERS = {
    "accounts": ["account_id", "hospital_name", "city", "state"],
    "payments": ["account_id", "claim_number", "payment_date", "amount", "reference"],
    "activities": [
        "account_id",
        "claim_number",
        "activity_date",
        "type",
        "author",
        "note",
    ],
    "claims": [
        "account_id",
        "claim_number",
        "patient_ref",
        "payer_name",
        "date_of_service",
        "billed_amount",
        "expected_amount",
        "denial_date",
        "denial_received_date",
        "denial_reason",
        "status",
        "next_follow_up",
        "created_at",
    ],
}
FACTS = (
    "patient_ref",
    "payer_id",
    "date_of_service",
    "billed_amount_cents",
    "expected_amount_cents",
    "denial_date",
    "denial_received_date",
    "denial_reason",
    "source_status",
    "next_follow_up",
)


def required(row, key):
    value = row[key].strip()
    if not value:
        raise ValueError(f"{key}: required")
    return value


def parse_date(value, field, optional=False):
    value = value.strip()
    if not value and optional:
        return None
    for pattern in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            parsed = datetime.strptime(value, pattern).date()
            if parsed.strftime(pattern) == value:
                return parsed
        except ValueError:
            pass
    raise ValueError(f"{field}: invalid date")


def parse_money(value, field):
    value = value.strip()
    if not re.fullmatch(r"\$?(?:\d+|[1-9]\d{0,2}(?:,\d{3})+)(?:\.\d{1,2})?", value):
        raise ValueError(f"{field}: invalid currency")
    try:
        return dollars_to_cents(Decimal(value.replace("$", "").replace(",", "")))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field}: invalid currency") from None


def process_account(session, row):
    external_id = required(row, "account_id")
    fields = {
        "name": required(row, "hospital_name"),
        "city": required(row, "city"),
        "state": required(row, "state"),
    }
    account = session.scalar(select(Account).where(Account.external_id == external_id))
    if account is None:
        account = Account(external_id=external_id, **fields)
        session.add(account)
        session.flush()
        return "accepted", [], account, None
    if all(getattr(account, key) == value for key, value in fields.items()):
        return "duplicate", [], account, None
    for key, value in fields.items():
        setattr(account, key, value)
    session.flush()
    return (
        "accepted",
        ["account descriptive fields updated; file has no version timestamp"],
        account,
        None,
    )


def process_claim(session, row):
    account = session.scalar(
        select(Account).where(Account.external_id == required(row, "account_id"))
    )
    if account is None:
        raise ValueError("account_id: unknown account")
    claim_number = normalize_claim_number(row["claim_number"])
    patient = required(row, "patient_ref")
    service = parse_date(row["date_of_service"], "date_of_service")
    denial = parse_date(row["denial_date"], "denial_date")
    received = parse_date(row["denial_received_date"], "denial_received_date", True)
    followup = parse_date(row["next_follow_up"], "next_follow_up", True)
    billed = parse_money(row["billed_amount"], "billed_amount")
    expected = parse_money(row["expected_amount"], "expected_amount")
    try:
        stamp = datetime.strptime(required(row, "created_at"), "%Y-%m-%dT%H:%M")
        if stamp.strftime("%Y-%m-%dT%H:%M") != row["created_at"].strip():
            raise ValueError
    except ValueError:
        raise ValueError("created_at: invalid source timestamp") from None
    reason = required(row, "denial_reason")
    status = required(row, "status")
    warnings = []
    if service > denial:
        warnings.append("service date after denial date")
    validity = receipt_date_validity(denial, received)
    if validity == ReceiptDateValidity.MISSING:
        warnings.append("denial received date missing")
    elif validity == ReceiptDateValidity.UNRELIABLE:
        warnings.append(
            "denial received date before denial date; deadline requires review"
        )
    payer_key = normalize_payer_name(row["payer_name"])
    payer = (
        session.scalar(select(Payer).where(Payer.normalized_key == payer_key))
        if payer_key
        else None
    )
    if payer_key and payer is None:
        payer = Payer(
            display_name=" ".join(row["payer_name"].split()), normalized_key=payer_key
        )
        session.add(payer)
        session.flush()
    claim = session.scalar(
        select(Claim).where(
            Claim.account_id == account.id, Claim.external_number == claim_number
        )
    )
    if claim is None:
        claim = Claim(account_id=account.id, external_number=claim_number)
        session.add(claim)
        session.flush()
    facts = {
        "patient_ref": patient,
        "payer_id": payer.id if payer else None,
        "date_of_service": service,
        "billed_amount_cents": billed,
        "expected_amount_cents": expected,
        "denial_date": denial,
        "denial_received_date": received,
        "denial_reason": reason,
        "source_status": status,
        "next_follow_up": followup,
    }
    existing = session.scalars(
        select(ClaimVersion).where(
            ClaimVersion.claim_id == claim.id, ClaimVersion.source_created_at == stamp
        )
    ).all()
    for version in existing:
        if all(getattr(version, key) == value for key, value in facts.items()):
            return "duplicate", warnings, account, version
    version = ClaimVersion(
        claim_id=claim.id,
        source_created_at=stamp,
        source_claim_number=row["claim_number"],
        source_payer_name=row["payer_name"],
        **facts,
    )
    session.add(version)
    session.flush()
    if existing:
        return (
            "conflict",
            warnings + ["same source timestamp has conflicting facts"],
            account,
            version,
        )
    return "accepted", warnings, account, version


def prior_observation(session, run, row_number, fingerprint):
    return session.scalar(
        select(ImportRow)
        .join(ImportRun, ImportRow.run_id == ImportRun.id)
        .where(
            ImportRun.file_type == run.file_type,
            ImportRun.file_hash == run.file_hash,
            ImportRun.id != run.id,
            ImportRow.row_number == row_number,
            ImportRow.fingerprint == fingerprint,
            ImportRow.outcome.in_(["accepted", "duplicate"]),
        )
        .order_by(ImportRun.started_at)
        .limit(1)
    )


def process_payment(session, row, run, row_number, fingerprint):
    account = session.scalar(
        select(Account).where(Account.external_id == required(row, "account_id"))
    )
    if account is None:
        raise ValueError("account_id: unknown account")
    number = required(row, "claim_number")
    claim = resolve_claim(session, account.id, number)
    reference = row["reference"]
    key = normalize_payment_reference(reference)
    candidate = Payment(
        account_id=account.id,
        claim_id=claim.id if claim else None,
        source_claim_number=row["claim_number"],
        raw_reference=reference,
        payment_date=parse_date(row["payment_date"], "payment_date"),
        amount_cents=parse_money(row["amount"], "amount"),
        state="accepted" if claim and key else "unresolved",
    )
    existing = (
        session.scalar(
            select(Payment).where(
                Payment.account_id == account.id, Payment.normalized_reference == key
            )
        )
        if key
        else None
    )
    if key is None:
        prior = prior_observation(session, run, row_number, fingerprint)
        if prior and prior.payment_id:
            return (
                "duplicate",
                ["payment reference missing"],
                account,
                session.get(Payment, prior.payment_id),
            )
    classification = classify_payment(existing, candidate)
    warnings = (
        []
        if claim and key
        else [
            "claim reference unresolved" if not claim else "payment reference missing"
        ]
    )
    if classification == PaymentClassification.DUPLICATE:
        return "duplicate", warnings, account, existing
    if classification == PaymentClassification.CONFLICT:
        existing.state = "conflict"
        session.flush()
        return (
            "conflict",
            ["payment reference conflicts with existing facts"],
            account,
            existing,
        )
    session.add(candidate)
    session.flush()
    return "accepted", warnings, account, candidate


def process_activity(session, row, run, row_number, fingerprint):
    account = session.scalar(
        select(Account).where(Account.external_id == required(row, "account_id"))
    )
    if account is None:
        raise ValueError("account_id: unknown account")
    claim = resolve_claim(session, account.id, required(row, "claim_number"))
    if claim is None:
        raise ValueError("claim_number: unresolved claim")
    day = parse_date(row["activity_date"], "activity_date")
    source_type = required(row, "type")
    author = required(row, "author")
    prior = prior_observation(session, run, row_number, fingerprint)
    if prior and prior.activity_id:
        return "duplicate", [], account, session.get(Activity, prior.activity_id)
    possible = session.scalar(
        select(ImportRow)
        .join(ImportRun, ImportRow.run_id == ImportRun.id)
        .where(
            ImportRun.file_type == "activities",
            ImportRun.file_hash != run.file_hash,
            ImportRow.fingerprint == fingerprint,
            ImportRow.activity_id.is_not(None),
        )
        .limit(1)
    )
    if possible:
        return (
            "conflict",
            ["possible duplicate activity in a different source file; review required"],
            account,
            session.get(Activity, possible.activity_id),
        )
    activity = create_activity(
        session,
        claim_id=claim.id,
        activity_date=day,
        source_type=source_type,
        note=row["note"],
        actor_label=author,
        actor_kind="source",
    )
    return "accepted", [], account, activity


def import_file(
    session: Session, file_type: str, filename: str, data: bytes, actor_user_id=None
) -> ImportRun:
    if file_type not in HEADERS:
        raise ValueError("Unsupported import type")
    run = ImportRun(
        file_type=file_type,
        actor_user_id=actor_user_id,
        filename=Path(filename).name,
        file_hash=hashlib.sha256(data).hexdigest(),
        status="running",
    )
    session.add(run)
    session.commit()
    try:
        reader = csv.reader(
            io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
        )
        if next(reader, None) != HEADERS[file_type]:
            raise ValueError("Incompatible CSV headers")
        row_number = 0
        while True:
            try:
                values = next(reader)
            except StopIteration:
                break
            except csv.Error:
                raise ValueError("Malformed CSV syntax; import stopped") from None
            row_number += 1
            raw = json.dumps(values, ensure_ascii=False)
            fingerprint = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            try:
                if len(values) != len(HEADERS[file_type]):
                    raise ValueError("Invalid column count")
                row = dict(zip(HEADERS[file_type], values))
                if file_type == "accounts":
                    outcome, issues, account, entity = process_account(session, row)
                elif file_type == "claims":
                    outcome, issues, account, entity = process_claim(session, row)
                elif file_type == "payments":
                    outcome, issues, account, entity = process_payment(
                        session, row, run, row_number, fingerprint
                    )
                else:
                    outcome, issues, account, entity = process_activity(
                        session, row, run, row_number, fingerprint
                    )
                result = ImportRow(
                    run_id=run.id,
                    row_number=row_number,
                    fingerprint=fingerprint,
                    outcome=outcome,
                    issues=json.dumps(issues),
                    account_id=account.id,
                    claim_version_id=entity.id
                    if file_type == "claims" and entity
                    else None,
                    payment_id=entity.id
                    if file_type == "payments" and entity
                    else None,
                    activity_id=entity.id
                    if file_type == "activities" and entity
                    else None,
                )
                session.add(result)
            except ValueError as exc:
                session.rollback()
                outcome, issues = "rejected", [str(exc)]
                session.add(
                    ImportRow(
                        run_id=run.id,
                        row_number=row_number,
                        fingerprint=fingerprint,
                        outcome=outcome,
                        issues=json.dumps(issues),
                    )
                )
            run.total += 1
            setattr(
                run,
                {
                    "accepted": "accepted",
                    "duplicate": "duplicates",
                    "rejected": "rejected",
                    "conflict": "conflicts",
                }[outcome],
                getattr(
                    run,
                    {
                        "accepted": "accepted",
                        "duplicate": "duplicates",
                        "rejected": "rejected",
                        "conflict": "conflicts",
                    }[outcome],
                )
                + 1,
            )
            if issues and outcome != "rejected":
                run.warnings += 1
            session.commit()
        run.status = "completed"
    except (UnicodeDecodeError, ValueError) as exc:
        run.status = "failed"
        run.error = "Invalid UTF-8" if isinstance(exc, UnicodeDecodeError) else str(exc)
    run.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    session.commit()
    return run
