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

Entry point:

    python -m client_hunter.launch --help
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
