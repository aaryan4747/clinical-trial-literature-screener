"""Interactive CLI for the Clinical Trial Literature Screener with Human-in-the-Loop Gmail review."""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Literal

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from src.config import AppError, get_settings, redact_secrets
from src.orchestrator import ScreenerOrchestrator
from src.schemas import ScreenerState

console = Console()

SAMPLE_QUESTIONS: dict[str, tuple[str, Literal["both", "synthetic_only", "pubmed_only"]]] = {
    "1": (
        "What do the eligible synthetic trials report about metformin and cardiovascular outcomes?",
        "synthetic_only",
    ),
    "2": (
        "Which synthetic studies qualify under the screening rules?",
        "synthetic_only",
    ),
    "3": (
        "Which recent PubMed trials investigate metformin and cardiovascular outcomes in adults with type 2 diabetes?",
        "pubmed_only",
    ),
}


def _display_screening_results(state: ScreenerState) -> None:
    """Render retrieval diagnostics, screening decisions, and Critic audit in the terminal."""
    search_result = state["search_result"]

    console.print(
        Panel(
            f"[bold]Search Date:[/bold] {search_result.search_date}\n"
            f"[bold]'Recent' Definition:[/bold] {search_result.recent_definition}\n"
            f"[bold]Synthetic RAG Records:[/bold] {len(search_result.synthetic_records)}\n"
            f"[bold]Live PubMed Records:[/bold] {len(search_result.pubmed_records)}\n"
            f"[bold]PubMed Query:[/bold] {search_result.query_used_for_pubmed or 'N/A (not queried)'}",
            title="1. Search / Retrieval Agent",
            border_style="cyan",
        )
    )

    if state.get("warnings"):
        console.print(
            Panel(
                "\n".join(f"- {w}" for w in state["warnings"]),
                title="Warnings",
                border_style="yellow",
            )
        )
    if state.get("errors"):
        console.print(
            Panel(
                "\n".join(f"- {e}" for e in state["errors"]),
                title="Errors / Missing Evidence",
                border_style="red",
            )
        )

    table = Table(title="2. Eligibility Agent — Screening Decisions", show_lines=True)
    table.add_column("Record ID", style="bold")
    table.add_column("Source")
    table.add_column("Year")
    table.add_column("Decision")
    table.add_column("Failed Rules / Missing Details")
    table.add_column("Rationale")

    color_map = {"include": "green", "exclude": "red", "needs_review": "yellow"}
    for dec in state.get("screening_decisions", []):
        color = color_map.get(dec.decision, "white")
        detail_items = dec.failed_rules or dec.missing_details
        table.add_row(
            dec.record_id,
            dec.source_type,
            str(dec.publication_year or "n/a"),
            f"[{color}]{dec.decision.upper()}[/{color}]",
            "; ".join(detail_items) if detail_items else "All criteria met",
            dec.rationale,
        )
    console.print(table)

    critic = state.get("critic_review")
    if critic:
        verdict_color = "green" if critic.verdict == "pass" else "yellow"
        issues = "\n".join(f"- {i}" for i in critic.issues_found) or "None"
        console.print(
            Panel(
                f"[bold]Verdict:[/bold] [{verdict_color}]{critic.verdict.upper()}[/{verdict_color}]\n"
                f"[bold]Revisions Performed:[/bold] {state.get('revision_count', 0)} / {state.get('max_revisions', 2)}\n"
                f"[bold]Checks Summary:[/bold] {critic.checks_summary}\n"
                f"[bold]Remaining Issues:[/bold] {issues}",
                title="4. Critic Agent Audit",
                border_style=verdict_color,
            )
        )


def _display_email_preview(orchestrator: ScreenerOrchestrator, state: ScreenerState) -> dict[str, str]:
    """Show the exact email draft that will be sent upon human approval."""
    preview = orchestrator.build_email_preview(state)
    hash_display = preview["content_hash"][:16] + "..." if preview["content_hash"] else "(pending recipient)"
    console.print(
        Panel(
            f"[bold]Recipient:[/bold] {preview['recipient'] or '(NOT SET — press E to set)'}\n"
            f"[bold]Subject:[/bold]   {preview['subject']}\n"
            f"[bold]Hash:[/bold]      {hash_display}\n\n"
            f"{preview['body']}",
            title="Human Review Gate — Exact Email Preview",
            border_style="magenta",
        )
    )
    return preview


def run_human_review_loop(orchestrator: ScreenerOrchestrator, state: ScreenerState) -> ScreenerState:
    """Pause after Critic review and let the human approve, reject, or request changes."""
    while True:
        preview = _display_email_preview(orchestrator, state)
        console.print(
            "\n[bold]Human Review Actions:[/bold]\n"
            "  [green][A][/green] Approve and send this EXACT version via Gmail\n"
            "  [yellow][C][/yellow] Request content changes (re-runs Summarizer + Critic & requires re-approval)\n"
            "  [cyan][E][/cyan] Change recipient email (requires re-approval)\n"
            "  [red][R][/red] Reject (do not send)\n"
        )
        choice = Prompt.ask("Choose action", choices=["a", "c", "e", "r"], default="r").lower()

        if choice == "r":
            reason = Prompt.ask("Optional rejection note", default="Rejected by reviewer")
            state = orchestrator.reject_delivery(state, reason=reason)
            console.print(
                Panel(
                    f"[bold]Approval Status:[/bold] {state['approval'].status}\n"
                    f"[bold]Delivery Status:[/bold] {state['delivery'].status}\n"
                    f"[bold]Note:[/bold] {state['delivery'].error_message}",
                    title="Rejected — No Email Sent",
                    border_style="red",
                )
            )
            return state

        if choice == "e":
            new_recipient = Prompt.ask("Enter recipient email address")
            state = orchestrator.apply_human_changes(state, new_recipient=new_recipient)
            console.print("[cyan]Recipient updated. Fresh approval is required below.[/cyan]\n")
            continue

        if choice == "c":
            feedback = Prompt.ask("Describe the changes you want")
            console.print("[yellow]Revising report with Summarizer & Critic agents...[/yellow]")
            try:
                state = orchestrator.apply_human_changes(state, change_request=feedback)
            except (AppError, ValueError) as exc:
                console.print(
                    Panel(redact_secrets(str(exc)), title="Revision Error", border_style="red")
                )
                continue
            _display_screening_results(state)
            console.print("[yellow]Draft updated. Fresh approval is required below.[/yellow]\n")
            continue

        if choice == "a":
            if not preview["recipient"]:
                console.print(
                    "[red]Recipient email is empty. Press [E] to set a recipient first so you can review and approve the final version.[/red]"
                )
                continue

            confirm = Prompt.ask(
                f"Confirm sending this EXACT version to [bold]{preview['recipient']}[/bold]?",
                choices=["yes", "no"],
                default="no",
            )
            if confirm != "yes":
                console.print("[yellow]Send cancelled; returning to review menu.[/yellow]")
                continue

            try:
                state = orchestrator.approve_and_send(state)
            except (AppError, ValueError) as exc:
                console.print(
                    Panel(redact_secrets(str(exc)), title="Delivery Validation Error", border_style="red")
                )
                continue

            delivery = state["delivery"]
            border = "green" if delivery.status == "sent" else "red"
            key_display = delivery.idempotency_key[:16] + "..." if delivery.idempotency_key else "N/A"
            console.print(
                Panel(
                    f"[bold]Approval Status:[/bold]  {state['approval'].status}\n"
                    f"[bold]Delivery Status:[/bold]  {delivery.status}\n"
                    f"[bold]Recipient:[/bold]        {delivery.recipient}\n"
                    f"[bold]Gmail Message ID:[/bold] {delivery.gmail_message_id or 'N/A'}\n"
                    f"[bold]Idempotency Key:[/bold]  {key_display}\n"
                    f"[bold]Details:[/bold]          {delivery.error_message or 'Delivered cleanly.'}",
                    title="Delivery Result",
                    border_style=border,
                )
            )
            return state


def parse_args() -> argparse.Namespace:
    """Parse command-line options for running the screener."""
    parser = argparse.ArgumentParser(
        description="GenAI Multi-Agent Clinical Trial Literature Screener (CLI)"
    )
    parser.add_argument("--question", "-q", type=str, help="Clinical research question")
    parser.add_argument(
        "--sample",
        choices=["1", "2", "3"],
        help="Run one of the 3 assignment sample questions (1, 2, or 3)",
    )
    parser.add_argument(
        "--mode",
        choices=["both", "synthetic_only", "pubmed_only"],
        default=None,
        help="Which retrieval sources to query",
    )
    parser.add_argument(
        "--recipient",
        type=str,
        default=None,
        help="Recipient Gmail address for delivery after approval",
    )
    return parser.parse_args()


def main() -> int:
    """CLI entrypoint."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = parse_args()
    settings = get_settings()

    if args.sample:
        question, default_mode = SAMPLE_QUESTIONS[args.sample]
        search_mode = args.mode or default_mode
    elif args.question:
        question = args.question
        search_mode = args.mode or "both"
    else:
        console.print(
            Panel(
                "Sample Questions:\n"
                "  [1] What do the eligible synthetic trials report about metformin and cardiovascular outcomes?\n"
                "  [2] Which synthetic studies qualify under the screening rules?\n"
                "  [3] Which recent PubMed trials investigate metformin and cardiovascular outcomes in adults with type 2 diabetes?\n"
                "  Or type your own research question.",
                title="Clinical Trial Literature Screener",
                border_style="blue",
            )
        )
        raw = Prompt.ask("Enter question or sample number (1/2/3)")
        if raw.strip() in SAMPLE_QUESTIONS:
            question, default_mode = SAMPLE_QUESTIONS[raw.strip()]
            search_mode = args.mode or default_mode
        else:
            question = raw.strip()
            search_mode = args.mode or Prompt.ask(
                "Search mode",
                choices=["both", "synthetic_only", "pubmed_only"],
                default="both",
            )

    recipient = args.recipient or settings.default_recipient_email

    console.print(
        f"\n[bold cyan]Running multi-agent pipeline[/bold cyan] "
        f"(mode={search_mode}, model={settings.gemini_model})..."
    )
    try:
        orchestrator = ScreenerOrchestrator(
            settings=settings,
            on_progress=lambda msg: console.print(f"[dim]{msg}[/dim]"),
        )
        state = orchestrator.run_screening(
            question=question,
            search_mode=search_mode,
            recipient_email=recipient or None,
        )
    except (AppError, ValueError) as exc:
        console.print(
            Panel(redact_secrets(str(exc)), title="Pipeline Error", border_style="red")
        )
        return 1

    _display_screening_results(state)
    run_human_review_loop(orchestrator, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
