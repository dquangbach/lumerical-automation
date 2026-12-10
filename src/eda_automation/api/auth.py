"""Bearer token and API key authentication dependencies for FastAPI routes."""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request, status


def verify_api_token(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """Validate ``Authorization: Bearer <token>`` or ``X-API-Key`` when ``EDA_API_TOKEN`` is set."""
    expected_token: str | None = getattr(request.app.state.settings, "api_token", None)
    if not expected_token:
        return

    provided_token: str | None = None
    if authorization:
        scheme, _, credentials = authorization.partition(" ")
        if scheme.lower() == "bearer" and credentials.strip():
            provided_token = credentials.strip()
    if provided_token is None and x_api_key:
        provided_token = x_api_key.strip()

    if not provided_token or not hmac.compare_digest(provided_token, expected_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API token. Provide 'Authorization: Bearer <token>' or 'X-API-Key'.",
            headers={"WWW-Authenticate": "Bearer"},
        )
