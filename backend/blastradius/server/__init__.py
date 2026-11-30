"""FastAPI backend server for BlastRadius reports and interactive UI."""

from blastradius.server.app import create_app, load_demo_report

__all__ = ["create_app", "load_demo_report"]
