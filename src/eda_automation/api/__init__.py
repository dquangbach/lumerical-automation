"""FastAPI application for remote Lumerical EDA automation."""

from eda_automation.api.app import app, create_app

__all__ = ["app", "create_app"]
