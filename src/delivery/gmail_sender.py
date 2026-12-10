"""Gmail API OAuth delivery (gmail.send scope) with strict approval & idempotency guards."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import socket
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from langsmith import traceable

from src.config import (
    AuthenticationError,
    InvalidInputError,
    Settings,
    get_settings,
    redact_secrets,
)
from src.schemas import (
    ApprovalRecord,
    DeliveryRecord,
    EvidenceRow,
    SynthesisReport,
    utc_now_iso,
)

logger = logging.getLogger(__name__)

# Minimal least-privilege OAuth scope required by the assignment.
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_email_address(email: str) -> str:
    """Validate basic recipient email syntax."""
    cleaned = email.strip()
    if not _EMAIL_RE.match(cleaned):
        raise InvalidInputError(f"Invalid recipient email address: '{cleaned}'")
    return cleaned


def compute_content_hash(recipient: str, subject: str, body: str) -> str:
    """Deterministic SHA-256 fingerprint of recipient + subject + exact email body.

    Any change to recipient, subject, or body changes this hash and invalidates
    prior human approval, ensuring only the exact approved version can be sent.
    """
    canonical = f"{recipient.strip().lower()}\n---\n{subject.strip()}\n---\n{body}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _format_evidence_table(rows: list[EvidenceRow]) -> str:
    """Render EvidenceRow list as a readable plain-text table for email delivery."""
    if not rows:
        return "  (No qualifying included studies in this section.)"

    lines: list[str] = []
    for row in rows:
        citation = row.citation_url or "Synthetic test fixture (no external URL)"
        lines.append(
            f"- [{row.record_id}] ({row.publication_year or 'n/a'}) {row.title}\n"
            f"    Design: {row.study_design} | Sample Size: {row.sample_size}\n"
            f"    Comparison: {row.intervention_vs_comparator}\n"
            f"    Outcome: {row.primary_outcome}\n"
            f"    Key Finding: {row.key_finding}\n"
            f"    Limitations: {row.limitations}\n"
            f"    Citation: {citation}"
        )
    return "\n".join(lines)


def render_email_body(report: SynthesisReport, question: str) -> str:
    """Render a SynthesisReport into an email body with clear synthetic vs. real separation."""
    limitations = (
        "\n".join(f"- {item}" for item in report.limitations_and_missing_evidence)
        if report.limitations_and_missing_evidence
        else "- None noted."
    )

    return "\n".join(
        [
            f"Research Question: {question}",
            f"Search Date: {report.search_date}",
            f"Definition of 'Recent': {report.recent_definition}",
            "",
            "=" * 72,
            "SECTION A: SYNTHETIC TEST FIXTURES (FICTIONAL — NOT REAL MEDICAL EVIDENCE)",
            "=" * 72,
            "",
            "Plain-Language Synthesis (Synthetic Included Trials Only):",
            report.synthetic_plain_language_synthesis,
            "",
            "Cited Evidence Table (Synthetic Included Trials):",
            _format_evidence_table(report.synthetic_evidence_table),
            "",
            "=" * 72,
            "SECTION B: LIVE PUBMED CLINICAL LITERATURE (REAL PUBLIC SOURCES)",
            "=" * 72,
            "",
            "Plain-Language Synthesis (Live PubMed Included Trials Only):",
            report.pubmed_plain_language_synthesis,
            "",
            "Cited Evidence Table (Live PubMed Included Trials):",
            _format_evidence_table(report.pubmed_evidence_table),
            "",
            "=" * 72,
            "SCREENING DECISIONS (EXCLUDED & NEEDS-REVIEW STUDIES)",
            "=" * 72,
            report.screening_decisions_summary,
            "",
            "=" * 72,
            "LIMITATIONS & MISSING EVIDENCE",
            "=" * 72,
            limitations,
            "",
            "-" * 72,
            report.safety_disclaimer,
        ]
    )


class DeliveryLedger:
    """File-backed idempotency ledger that prevents duplicate or blind-retry email sends."""

    def __init__(self, ledger_path: Path) -> None:
        self.ledger_path = Path(ledger_path)

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.ledger_path.exists():
            return {}
        try:
            return json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def get(self, idempotency_key: str) -> DeliveryRecord | None:
        data = self._load()
        entry = data.get(idempotency_key)
        return DeliveryRecord.model_validate(entry) if entry else None

    def record(self, delivery: DeliveryRecord) -> None:
        data = self._load()
        data[delivery.idempotency_key] = delivery.model_dump()
        self._save(data)


class GmailSender:
    """Sends human-approved email drafts via Gmail API OAuth (gmail.send scope only)."""

    def __init__(
        self,
        settings: Settings | None = None,
        gmail_service: Any | None = None,
        ledger: DeliveryLedger | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._service = gmail_service
        self.ledger = ledger or DeliveryLedger(self.settings.delivery_ledger_path)

    def _get_gmail_service(self) -> Any:
        """Build an authenticated Gmail API service using OAuth Desktop credentials."""
        if self._service is not None:
            return self._service

        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build

        creds = None
        token_path = self.settings.gmail_token_path
        creds_path = self.settings.gmail_credentials_path

        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), GMAIL_SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not creds_path.exists():
                    raise AuthenticationError(
                        f"Gmail OAuth credentials file not found at '{creds_path}'. "
                        "Download your Desktop OAuth JSON from Google Cloud Console and place it there."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(creds_path), GMAIL_SCOPES
                )
                creds = flow.run_local_server(port=0)
            token_path.parent.mkdir(parents=True, exist_ok=True)
            token_path.write_text(creds.to_json(), encoding="utf-8")

        self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    @staticmethod
    def _build_raw_message(recipient: str, subject: str, body: str) -> dict[str, str]:
        """Construct base64url-encoded RFC 2822 message payload for Gmail API."""
        msg = EmailMessage()
        msg["To"] = recipient
        msg["Subject"] = subject
        msg.set_content(body)
        encoded = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        return {"raw": encoded}

    @traceable(name="gmail_send_approved_email", run_type="tool")
    def send_approved_email(
        self,
        *,
        approval: ApprovalRecord,
        recipient: str,
        subject: str,
        body: str,
    ) -> DeliveryRecord:
        """Send an email ONLY if human approval matches the exact recipient/subject/body hash.

        Safety guarantees:
        1. Blocks sending unless `approval.status == "approved"`.
        2. Blocks sending if recipient, subject, or body changed after approval.
        3. Blocks duplicate sends if this exact payload was already sent.
        4. Never blindly resends after an uncertain network/timeout error during send.
        """
        validated_recipient = validate_email_address(recipient)
        current_hash = compute_content_hash(validated_recipient, subject, body)

        # Gate 1: Explicit approval required
        if approval.status != "approved":
            return DeliveryRecord(
                status="not_sent",
                idempotency_key=current_hash,
                recipient=validated_recipient,
                subject=subject,
                error_message=f"Blocked: approval status is '{approval.status}', not 'approved'.",
                timestamp=utc_now_iso(),
            )

        # Gate 2: Exact-version match (any edit to content or recipient requires re-approval)
        if approval.content_hash != current_hash:
            return DeliveryRecord(
                status="not_sent",
                idempotency_key=current_hash,
                recipient=validated_recipient,
                subject=subject,
                error_message=(
                    "Blocked: content or recipient changed after human approval. "
                    "Fresh approval is required before sending."
                ),
                timestamp=utc_now_iso(),
            )

        # Gate 3: Idempotency check (prevent duplicates & blind resends on uncertain outcome)
        existing = self.ledger.get(current_hash)
        if existing is not None:
            if existing.status == "sent":
                return DeliveryRecord(
                    status="duplicate_blocked",
                    idempotency_key=current_hash,
                    recipient=validated_recipient,
                    subject=subject,
                    gmail_message_id=existing.gmail_message_id,
                    error_message=(
                        f"Duplicate send prevented: already delivered as message "
                        f"{existing.gmail_message_id} at {existing.timestamp}."
                    ),
                    timestamp=utc_now_iso(),
                )
            if existing.status == "uncertain_do_not_resend":
                return DeliveryRecord(
                    status="uncertain_do_not_resend",
                    idempotency_key=current_hash,
                    recipient=validated_recipient,
                    subject=subject,
                    error_message=(
                        "Previous send attempt had an uncertain network outcome. "
                        "Check your Gmail Sent folder before manually re-approving a new version."
                    ),
                    timestamp=utc_now_iso(),
                )

        # Execute Gmail API send (single attempt — NEVER blindly retry a send!)
        try:
            service = self._get_gmail_service()
            raw_payload = self._build_raw_message(validated_recipient, subject, body)
            response = (
                service.users()
                .messages()
                .send(userId="me", body=raw_payload)
                .execute()
            )
            delivery = DeliveryRecord(
                status="sent",
                idempotency_key=current_hash,
                recipient=validated_recipient,
                subject=subject,
                gmail_message_id=response.get("id"),
                timestamp=utc_now_iso(),
            )
            self.ledger.record(delivery)
            return delivery

        except AuthenticationError as exc:
            delivery = DeliveryRecord(
                status="failed",
                idempotency_key=current_hash,
                recipient=validated_recipient,
                subject=subject,
                error_message=redact_secrets(str(exc)),
                timestamp=utc_now_iso(),
            )
            self.ledger.record(delivery)
            return delivery

        except (TimeoutError, socket.timeout, ConnectionError) as exc:
            # Uncertain outcome: server may have accepted the send before the connection dropped.
            delivery = DeliveryRecord(
                status="uncertain_do_not_resend",
                idempotency_key=current_hash,
                recipient=validated_recipient,
                subject=subject,
                error_message=(
                    f"Uncertain send outcome (network/timeout); blind resend blocked: "
                    f"{redact_secrets(str(exc))}"
                ),
                timestamp=utc_now_iso(),
            )
            self.ledger.record(delivery)
            return delivery

        except Exception as exc:
            # Check for Google API HTTP error status to separate definite 4xx failure vs uncertain 5xx
            status_code = getattr(getattr(exc, "resp", None), "status", None)
            if status_code in (400, 401, 403):
                status = "failed"
            else:
                status = "uncertain_do_not_resend"
            delivery = DeliveryRecord(
                status=status,
                idempotency_key=current_hash,
                recipient=validated_recipient,
                subject=subject,
                error_message=redact_secrets(str(exc)),
                timestamp=utc_now_iso(),
            )
            self.ledger.record(delivery)
            return delivery
