"""Check the Pabau connection: credentials, region, scopes, staff and teams.

Run:  python -m app.check_pabau
It finds the clinic's region if PABAU_REGION is wrong, and prints the staff and
team ids you need for staff_routing.yaml and PABAU_BOT_USER_ID.
"""

from __future__ import annotations

import asyncio
import sys

import httpx

from .config import get_settings
from .pabau import REGIONS, PabauClient, PabauError

NEEDED_SCOPES = {
    "clients.read",
    "clients.contact.read",
    "clients.create",
    "clients.notes.read",
    "leads.read",
    "leads.create",
    "leads.contact.read",
    "leads.notes.read",
    "leads.marketing.read",
    "communications.read",
    "communications.create",
    "activities.read",
    "activities.create",
    "activities.subject.read",
    "activities.note.read",
    "activities.types.read",
}
# Only this check script uses these, to list ids for you.
HELPFUL_SCOPES = {"staff.read", "teams.read", "catalogue.read", "catalogue.marketing-sources.read"}


async def main() -> int:
    s = get_settings()
    if not (s.pabau_company_id and s.pabau_client_id and s.pabau_client_secret):
        print("Set PABAU_COMPANY_ID, PABAU_CLIENT_ID and PABAU_CLIENT_SECRET in .env first.")
        return 1
    async with httpx.AsyncClient(timeout=20) as http:
        pabau = None
        regions = [s.pabau_region] + [r for r in REGIONS if r != s.pabau_region]
        for region in regions:
            candidate = PabauClient(
                http,
                region=region,
                company_id=s.pabau_company_id,
                client_id=s.pabau_client_id,
                client_secret=s.pabau_client_secret,
                api_version=s.pabau_api_version,
            )
            try:
                scopes = await candidate.check_credentials()
            except PabauError as e:
                print(f"  region {region}: {e}")
                continue
            pabau = candidate
            print(f"\nConnected to Pabau, region '{region}'.")
            if region != s.pabau_region:
                print(f"  -> Set PABAU_REGION={region} in .env")
            break
        if pabau is None:
            print("\nCould not get a token in any region. Check the company id and the API key.")
            return 1

        missing = sorted(NEEDED_SCOPES - scopes)
        if missing:
            print("\nThe API key is missing these permissions (edit the key in Pabau to add them):")
            for scope in missing:
                print(f"  - {scope}")
        else:
            print("All needed permissions are present.")
        if helpful := sorted(HELPFUL_SCOPES - scopes):
            print("Optional, so this script can list ids for you: " + ", ".join(helpful))

        print("\nStaff (use 'staff id' in staff_routing.yaml, 'user id' for PABAU_BOT_USER_ID):")
        staff = await pabau._request("GET", "/v1/staff", params={"limit": 200})
        for p in staff.get("data", []):
            if p.get("is_active", True):
                print(f"  staff id {p.get('id'):>8}   user id {p.get('user_id')!s:>8}   {p.get('full_name')}")

        try:
            teams = await pabau._request("GET", "/v1/teams", params={"limit": 100})
            print("\nTeams (use 'team id' in staff_routing.yaml):")
            for t in teams.get("data", []):
                print(f"  team id {t.get('id'):>8}   {t.get('name')}")
        except PabauError as e:
            print(f"\nCould not list teams: {e}")

        try:
            sources = await pabau._request("GET", "/v1/marketing-sources", params={"limit": 200})
            print("\nMarketing sources (for PABAU_WHATSAPP_SOURCE_ID / PABAU_INSTAGRAM_SOURCE_ID):")
            for src in sources.get("data", []):
                print(f"  source id {src.get('id'):>8}   {src.get('name')}")
        except PabauError as e:
            print(f"\nCould not list marketing sources: {e}")

        try:
            print(f"\nTask type used for handoffs: {await pabau.task_type_id(s.pabau_task_type_id or None)}")
        except PabauError as e:
            print(f"\nTask type: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
