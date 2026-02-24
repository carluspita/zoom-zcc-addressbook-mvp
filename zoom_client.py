from __future__ import annotations

import base64
import os
import threading
import time
from dataclasses import dataclass
from typing import Any

import requests


class ZoomApiError(Exception):
    pass


@dataclass
class TokenCache:
    token: str = ""
    expires_at: float = 0.0


class ZoomOAuthClient:
    """
    Server-to-Server OAuth for Zoom.
    Uses env vars only:
      ZOOM_ACCOUNT_ID
      ZOOM_CLIENT_ID
      ZOOM_CLIENT_SECRET
    """

    TOKEN_URL = "https://zoom.us/oauth/token"

    def __init__(self, timeout_seconds: int = 30) -> None:
        self.account_id = os.getenv("ZOOM_ACCOUNT_ID", "").strip()
        self.client_id = os.getenv("ZOOM_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("ZOOM_CLIENT_SECRET", "").strip()
        self.timeout_seconds = timeout_seconds
        self._cache = TokenCache()
        self._lock = threading.Lock()

    def validate_env(self) -> None:
        missing = []
        if not self.account_id:
            missing.append("ZOOM_ACCOUNT_ID")
        if not self.client_id:
            missing.append("ZOOM_CLIENT_ID")
        if not self.client_secret:
            missing.append("ZOOM_CLIENT_SECRET")
        if missing:
            raise ZoomApiError(f"Missing required environment variables: {', '.join(missing)}")

    def get_access_token(self, force_refresh: bool = False) -> str:
        self.validate_env()
        with self._lock:
            now = time.time()
            if (
                not force_refresh
                and self._cache.token
                and self._cache.expires_at > now + 60
            ):
                return self._cache.token

            creds = f"{self.client_id}:{self.client_secret}".encode("utf-8")
            auth_header = base64.b64encode(creds).decode("ascii")
            headers = {
                "Authorization": f"Basic {auth_header}",
                "Content-Type": "application/x-www-form-urlencoded",
            }
            params = {
                "grant_type": "account_credentials",
                "account_id": self.account_id,
            }

            resp = requests.post(
                self.TOKEN_URL,
                headers=headers,
                params=params,
                timeout=self.timeout_seconds,
            )
            if resp.status_code >= 400:
                raise ZoomApiError(
                    f"OAuth token request failed ({resp.status_code}): {resp.text[:500]}"
                )

            data = resp.json()
            token = data.get("access_token")
            expires_in = int(data.get("expires_in", 3600))
            if not token:
                raise ZoomApiError("OAuth token response did not include access_token")
            self._cache = TokenCache(token=token, expires_at=now + expires_in)
            return token


class ZoomHttpClient:
    BASE_URL = "https://api.zoom.us/v2"

    def __init__(self, oauth_client: ZoomOAuthClient, timeout_seconds: int = 45) -> None:
        self.oauth_client = oauth_client
        self.timeout_seconds = timeout_seconds
        self.session = requests.Session()

    def _headers(self) -> dict[str, str]:
        token = self.oauth_client.get_access_token()
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        retries: int = 3,
    ) -> requests.Response:
        url = f"{self.BASE_URL}{path}"
        last_exc: Exception | None = None

        for attempt in range(retries + 1):
            try:
                resp = self.session.request(
                    method=method.upper(),
                    url=url,
                    headers=self._headers(),
                    params=params,
                    json=json_body,
                    timeout=self.timeout_seconds,
                )

                # Retry on rate limit and transient server errors.
                if resp.status_code in {429, 500, 502, 503, 504} and attempt < retries:
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        sleep_for = float(retry_after) if retry_after else (2 ** attempt)
                    except ValueError:
                        sleep_for = float(2 ** attempt)
                    time.sleep(min(max(sleep_for, 0.5), 15))
                    # Token may be stale; refresh on 401 only.
                    continue

                if resp.status_code == 401 and attempt < retries:
                    self.oauth_client.get_access_token(force_refresh=True)
                    time.sleep(0.5)
                    continue

                return resp

            except requests.RequestException as exc:
                last_exc = exc
                if attempt < retries:
                    time.sleep(float(2 ** attempt))
                    continue
                raise ZoomApiError(f"HTTP request failed after retries: {exc}") from exc

        if last_exc:
            raise ZoomApiError(f"HTTP request failed: {last_exc}")
        raise ZoomApiError("HTTP request failed for unknown reason")
