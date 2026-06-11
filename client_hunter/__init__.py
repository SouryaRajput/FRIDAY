"""
ORION Client Hunter
===================
An intelligent sales-research and relationship-building system. Given the
project you're working on, Client Hunter analyses it, builds an Ideal Customer
Profile, discovers people *publicly* discussing the pains it solves, ranks them
by buying intent, drafts personalised outreach, and tracks every conversation in
a local CRM.

This is **not** a spam bot. It uses only publicly available information from
legitimate public APIs, never auto-sends anything, and is optimised for trust
and long-term reputation.

Architecture (clean, layered — each layer depends only on those beneath it):

    orchestrator        ClientHunter facade (what the voice intent calls)
    analytics/learning  metrics, weekly report, what-converts feedback loop
    followup            conversation status → drafted follow-ups
    outreach/approval   channel drafts + human-in-the-loop approval gate
    dossier             per-prospect research dossiers
    scoring             prospect scoring + decision-maker detection
    discovery           public-API source adapters + intent discovery
    analysis            project report + pain database
    workspace           active VS Code workspace detection + corpus reader
    crm                 SQLite persistence (memory/client_hunter.db)
    llm                 thin Groq wrapper with deterministic offline fallback

Entry points:

    python -m client_hunter.launch --help        # CLI (interactive approval REPL)
    python -m client_hunter.ui.launch            # premium desktop UI (PyQt6)
"""

__version__ = "1.1.0"

from client_hunter.orchestrator import ClientHunter, Campaign

__all__ = ["__version__", "ClientHunter", "Campaign"]


def open_ui(workspace_path: str = None, hunter: "ClientHunter" = None):
    """Convenience: construct (but don't exec) the desktop window. Returns a
    ``ClientHunterWindow``. PyQt6 is imported lazily so the rest of the package
    works headless. The caller is responsible for the QApplication + event loop;
    see ``client_hunter.ui.launch`` for a complete entry point."""
    from client_hunter.ui import ClientHunterWindow
    return ClientHunterWindow(hunter=hunter, workspace_path=workspace_path)

