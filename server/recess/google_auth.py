"""Local Google sign-in (Week 1). The hosted multi-user version replaces this in Week 2."""

from __future__ import annotations

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .config import GOOGLE_SCOPES, Settings


def sign_in(settings: Settings) -> Credentials:
    """Open the browser for Google sign-in and save the token."""
    if not settings.client_secrets_path.exists():
        raise FileNotFoundError(
            f"Put your Google OAuth client file at {settings.client_secrets_path} (see README, step 2)."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(settings.client_secrets_path), GOOGLE_SCOPES)
    creds = flow.run_local_server(port=0)
    settings.token_path.write_text(creds.to_json())
    settings.token_path.chmod(0o600)
    return creds


def load_credentials(settings: Settings) -> Credentials:
    if not settings.token_path.exists():
        raise RuntimeError("Not signed in to Google yet. Run: recess auth")
    creds = Credentials.from_authorized_user_file(str(settings.token_path), GOOGLE_SCOPES)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        settings.token_path.write_text(creds.to_json())
    return creds


def services(creds: Credentials) -> dict:
    return {
        "gmail": build("gmail", "v1", credentials=creds, cache_discovery=False),
        "calendar": build("calendar", "v3", credentials=creds, cache_discovery=False),
        "people": build("people", "v1", credentials=creds, cache_discovery=False),
    }


def account_email(gmail_service) -> str:
    return gmail_service.users().getProfile(userId="me").execute()["emailAddress"]
