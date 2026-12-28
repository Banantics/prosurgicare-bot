"""All settings come from environment variables (or a .env file). See .env.example."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# The teams a conversation can be handed to. The names are what Claude picks from,
# and what staff_routing.yaml maps to real Pabau staff members or teams.
DEPARTMENTS = ("medspa_coordinator", "booking_coordinator", "clinical_team", "manager")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # --- Claude -------------------------------------------------------------
    # ANTHROPIC_API_KEY is read by the Anthropic SDK itself.
    claude_model: str = "claude-opus-5-5"
    # How hard Claude thinks before replying. "low" is fastest; "medium" is the
    # model's default and a good balance for customer chat.
    claude_effort: str = "medium"
    history_messages: int = 40  # how many past messages Claude sees per reply

    # --- Meta (WhatsApp + Instagram) ---------------------------------------
    graph_api_version: str = "v27.0"
    meta_verify_token: str = ""  # any secret string; typed into the Meta webhook setup
    meta_app_secret: str = ""  # Meta App Dashboard > App settings > Basic > App secret
    # Apps using 'Instagram API with Instagram Login' have a separate Instagram app
    # secret that signs Instagram webhooks. Leave blank if you only have one secret.
    instagram_app_secret: str = ""

    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""

    instagram_account_id: str = ""  # the clinic's Instagram professional account ID
    instagram_access_token: str = ""
    instagram_graph_host: str = "graph.instagram.com"  # graph.facebook.com if using Facebook Login

    # --- Pabau --------------------------------------------------------------
    pabau_enabled: bool = True
    pabau_region: str = "us"  # uk, eu, us, sg or au
    pabau_company_id: str = ""
    pabau_client_id: str = ""
    pabau_client_secret: str = ""
    pabau_api_version: str = "2026-11-08"
    # Pabau needs every task to have an author: the user_id (not staff id) of a
    # staff account, e.g. a "WhatsApp Assistant" user created for the bot.
    pabau_bot_user_id: str = ""
    # Activity type used for tasks. Blank = look up a type named "Task" automatically.
    pabau_task_type_id: str = ""
    # Marketing sources for new leads (ids from GET /v1/marketing-sources). Optional.
    pabau_whatsapp_source_id: str = ""
    pabau_instagram_source_id: str = ""
    pabau_log_each_message: bool = True
    default_country_code: str = "1"  # Jamaica numbers are +1 876 ...

    # --- Behaviour ----------------------------------------------------------
    clinic_timezone: str = "America/Jamaica"
    # After a handoff the bot stays quiet on that chat. It resumes once this many
    # hours pass with no staff message in the chat.
    handoff_quiet_hours: float = 24
    # Flag an enquiry for follow-up when the customer stops replying for this long
    # without having been handed to staff.
    follow_up_after_hours: float = 24
    follow_up_check_minutes: float = 15
    # Wait this long after a message before replying, so several quick messages
    # from the customer get one combined answer.
    reply_debounce_seconds: float = 3

    database_path: str = str(PROJECT_ROOT / "data" / "bot.db")
    knowledge_dir: str = str(PROJECT_ROOT / "knowledge")
    staff_routing_file: str = str(PROJECT_ROOT / "staff_routing.yaml")

    @property
    def pabau_base_url(self) -> str:
        return f"https://api-partner-{self.pabau_region}.pabau.com"

    @property
    def pabau_configured(self) -> bool:
        return bool(
            self.pabau_enabled
            and self.pabau_company_id
            and self.pabau_client_id
            and self.pabau_client_secret
        )


class Route(BaseModel):
    """Who in Pabau gets the task when a conversation goes to a department."""

    label: str
    staff_id: str | None = None  # Pabau staff id (GET /v1/staff -> id)
    team_id: str | None = None  # or a Pabau team (GET /v1/teams -> id)


def load_routes(path: str) -> dict[str, Route]:
    file = Path(path)
    raw = yaml.safe_load(file.read_text()) if file.exists() else {}
    raw = raw or {}
    routes: dict[str, Route] = {}
    for dept in DEPARTMENTS:
        entry = raw.get(dept) or {}
        routes[dept] = Route(
            label=entry.get("label") or dept.replace("_", " ").title(),
            staff_id=_str_or_none(entry.get("staff_id")),
            team_id=_str_or_none(entry.get("team_id")),
        )
    return routes


def _str_or_none(value: object) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    return str(value).strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
