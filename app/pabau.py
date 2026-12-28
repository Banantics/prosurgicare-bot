"""Pabau API v1 client: the few calls the bot needs.

Docs: https://developer.pabau.com/docs/
Auth is OAuth client credentials against the clinic's regional host. Tokens last
15 minutes and are reused until shortly before they expire.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

log = logging.getLogger(__name__)

REGIONS = ("uk", "eu", "us", "sg", "au")


class PabauError(RuntimeError):
    pass


@dataclass
class PabauPerson:
    kind: str  # 'client' | 'lead'
    id: str
    first_name: str | None
    last_name: str | None


def clean_text(text: str, max_len: int | None = None, one_line: bool = False) -> str:
    """Pabau refuses < and > and control characters in text fields."""
    text = text.replace("<", "(").replace(">", ")")
    text = re.sub(r"[^\S\n\t ]|[\x00-\x08\x0b-\x1f\x7f]", " ", text)
    if one_line:
        text = " ".join(text.split())
    if max_len is not None and len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text.strip()


def phone_variants(phone: str, default_country_code: str) -> list[str]:
    """The ways a clinic might have typed a number, e.g. 18765551234 and 8765551234."""
    digits = re.sub(r"\D", "", phone)
    variants = [digits]
    if default_country_code and digits.startswith(default_country_code):
        variants.append(digits[len(default_country_code) :])
    return [v for v in dict.fromkeys(variants) if len(v) >= 7]


class PabauClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        region: str,
        company_id: str,
        client_id: str,
        client_secret: str,
        api_version: str = "2026-11-08",
    ):
        if region not in REGIONS:
            raise ValueError(f"PABAU_REGION must be one of {', '.join(REGIONS)}, not {region!r}")
        self.http = http
        self.region = region
        self.company_id = company_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.api_version = api_version
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = asyncio.Lock()
        self._task_type_id: str | None = None
        self.scopes: set[str] = set()

    @property
    def base_url(self) -> str:
        return f"https://api-partner-{self.region}.pabau.com"

    # --- auth ---------------------------------------------------------------

    async def _get_token(self, force: bool = False) -> str:
        async with self._token_lock:
            if not force and self._token and time.time() < self._token_expires - 60:
                return self._token
            resp = await self.http.post(
                f"{self.base_url}/v1/oauth/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "audience": f"clinic:{self.company_id}",
                },
            )
            if resp.status_code != 200:
                body = _safe_json(resp)
                code = body.get("error") or body.get("code") or resp.status_code
                hint = ""
                if code == "invalid_grant":
                    hint = (
                        f" Check PABAU_COMPANY_ID, and that the clinic's region is really"
                        f" '{self.region}' (run: python -m app.check_pabau)."
                    )
                elif code == "invalid_client":
                    hint = " Check PABAU_CLIENT_ID and PABAU_CLIENT_SECRET."
                raise PabauError(f"Pabau token request failed: {code}.{hint}")
            data = resp.json()
            self._token = data["access_token"]
            self._token_expires = time.time() + float(data.get("expires_in", 900))
            self.scopes = set(str(data.get("scope", "")).split())
            return self._token

    async def check_credentials(self) -> set[str]:
        """Mint a token and return the scopes it carries."""
        await self._get_token(force=True)
        return self.scopes

    # --- request helper -----------------------------------------------------

    async def _request(
        self, method: str, path: str, *, json: Any = None, params: dict | None = None
    ) -> dict[str, Any]:
        write = method in ("POST", "PATCH", "PUT", "DELETE") and not path.endswith("/search")
        idempotency_key = str(uuid.uuid4())  # same key on retries, so a retry can't duplicate
        refreshed = False
        for attempt in range(4):
            headers = {
                "Authorization": f"Bearer {await self._get_token()}",
                "Pabau-Api-Version": self.api_version,
            }
            if write:
                headers["Idempotency-Key"] = idempotency_key
            resp = await self.http.request(
                method, f"{self.base_url}{path}", json=json, params=params, headers=headers
            )
            if resp.status_code == 401 and not refreshed:
                refreshed = True
                await self._get_token(force=True)
                continue
            if resp.status_code == 307 and resp.headers.get("Pabau-Region") in REGIONS:
                new_region = resp.headers["Pabau-Region"]
                log.warning("Pabau says this clinic is in region %r; set PABAU_REGION=%s", new_region, new_region)
                self.region = new_region
                continue
            if resp.status_code in (409, 429, 503) and attempt < 3:
                wait = min(float(resp.headers.get("Retry-After", 2)), 30)
                await asyncio.sleep(wait)
                continue
            if resp.status_code >= 400:
                body = _safe_json(resp)
                raise PabauError(
                    f"Pabau {method} {path} failed ({resp.status_code}): "
                    f"{body.get('code')} {body.get('title') or ''} {body.get('detail') or ''}".strip()
                )
            return _safe_json(resp)
        raise PabauError(f"Pabau {method} {path} kept failing; giving up")

    # --- lookups ------------------------------------------------------------

    async def find_person_by_phone(self, phone: str, default_country_code: str) -> PabauPerson | None:
        """Find an existing client (preferred) or lead whose mobile or phone matches."""
        variants = phone_variants(phone, default_country_code)
        if not variants:
            return None
        groups = [
            {"filters": [{"propertyName": prop, "operator": "EQ", "value": v}]}
            for v in variants
            for prop in ("mobile", "phone")
        ][:5]  # Pabau allows at most 5 filter groups
        for kind, path in (("client", "/v1/clients/search"), ("lead", "/v1/leads/search")):
            body = {
                "filterGroups": groups,
                "sorts": [{"propertyName": "created_at", "direction": "DESCENDING"}],
                "limit": 5,
            }
            data = (await self._request("POST", path, json=body)).get("data") or []
            if kind == "lead":
                data = [d for d in data if not d.get("is_deleted")]
            if data:
                rec = data[0]
                return PabauPerson(kind, str(rec["id"]), rec.get("first_name"), rec.get("last_name"))
        return None

    # --- writes -------------------------------------------------------------

    async def create_lead(
        self,
        *,
        first_name: str,
        last_name: str | None,
        mobile: str | None,
        email: str | None,
        description: str,
        source_id: str | None,
        owner_staff_id: str | None = None,
        custom_tag: str | None = None,
    ) -> str:
        body: dict[str, Any] = {
            "first_name": clean_text(first_name, 200, one_line=True) or "Unknown",
            # Pabau requires a last name; the bot often only learns a first name.
            "last_name": clean_text(last_name or "", 200, one_line=True) or "(not given)",
            "notes": {"description": clean_text(description, 60000)},
        }
        contact = {}
        if mobile:
            contact["mobile"] = re.sub(r"[^\d+]", "", mobile)[:20]
        if email:
            contact["email"] = email.strip()[:200]
        if contact:
            body["contact"] = contact
        if source_id:
            body["marketing"] = {"source": {"id": source_id}}
        if owner_staff_id:
            body["owner"] = {"id": owner_staff_id}
        if custom_tag:
            body["custom_tag"] = clean_text(custom_tag, 255, one_line=True)
        data = (await self._request("POST", "/v1/leads", json=body)).get("data") or {}
        return str(data["id"])

    async def add_note(self, kind: str, record_id: str, text: str) -> None:
        if kind == "lead":
            await self._request("POST", f"/v1/leads/{record_id}/notes", json={"note": clean_text(text, 60000)})
        else:
            await self._request("POST", f"/v1/clients/{record_id}/notes", json={"text": clean_text(text, 60000)})

    async def log_message(
        self, kind: str, record_id: str, channel: str, direction: str, text: str, sent_at: float
    ) -> None:
        """Record one WhatsApp/Instagram message on the client's or lead's communications."""
        sent = datetime.fromtimestamp(min(sent_at, time.time()), tz=timezone.utc)
        body: dict[str, Any] = {
            "channel": channel,
            "direction": direction,
            "sent_at": sent.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "content": {"body": clean_text(text, 60000)},
            ("lead_id" if kind == "lead" else "client_id"): record_id,
        }
        await self._request("POST", "/v1/communications", json=body)

    async def task_type_id(self, configured: str | None) -> str:
        if configured:
            return configured
        if self._task_type_id:
            return self._task_type_id
        types = (await self._request("GET", "/v1/activity-types", params={"limit": 100})).get("data") or []
        active = [t for t in types if t.get("is_active", True) and not t.get("is_deleted")]
        chosen = next((t for t in active if str(t.get("name", "")).strip().lower() == "task"), None)
        chosen = chosen or (active[0] if active else None)
        if not chosen:
            raise PabauError("No activity types found in Pabau; set PABAU_TASK_TYPE_ID")
        self._task_type_id = str(chosen["id"])
        return self._task_type_id

    async def create_task(
        self,
        *,
        subject: str,
        note: str,
        created_by_user_id: str,
        task_type_id: str,
        person_kind: str | None,
        person_id: str | None,
        staff_id: str | None = None,
        team_id: str | None = None,
        due_in_hours: float | None = None,
    ) -> str:
        body: dict[str, Any] = {
            "subject": clean_text(subject, 55, one_line=True),
            "type": {"id": task_type_id},
            "created_by": {"id": created_by_user_id},
            "status": "todo",
            "note": {"text": clean_text(note, 60000)},
        }
        if staff_id:
            body["assigned_to"] = {"id": staff_id}
        if team_id:
            body["assigned_team"] = {"id": team_id}
        if person_kind and person_id:
            body[person_kind] = {"id": person_id}
        if due_in_hours is not None:
            due = datetime.fromtimestamp(time.time() + due_in_hours * 3600, tz=timezone.utc)
            body["due_end_at"] = due.isoformat(timespec="seconds").replace("+00:00", "Z")
        data = (await self._request("POST", "/v1/activities", json=body)).get("data") or {}
        return str(data.get("id", ""))


def _safe_json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {"data": data}
    except ValueError:
        return {}
