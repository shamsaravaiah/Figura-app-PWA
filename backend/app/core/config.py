from functools import lru_cache
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["dev", "demo", "prod"] = "dev"
    app_name: str = "figura-api"
    debug: bool = True
    cors_origins: str = "http://localhost:3000,http://localhost:5173"
    public_api_url: str = "http://localhost:8000"
    refresh_cookie_name: str = "figura_refresh"
    refresh_cookie_secure: bool = False
    refresh_cookie_domain: str | None = None

    auth_apple_enabled: bool = False
    auth_phone_otp_enabled: bool = False

    database_url: str = "postgresql+asyncpg://figura:figura@localhost:5432/figura"
    redis_url: str = "redis://localhost:6379/0"

    service_bus_connection_string: str = ""
    queue_prefix: str = "figura"

    azure_storage_connection_string: str = (
        "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
        "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/"
        "K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
    )
    blob_sas_ttl_minutes: int = 15

    jwt_private_key: str = ""
    jwt_public_key: str = ""
    jwt_access_ttl_minutes: int = 15
    jwt_refresh_ttl_days: int = 30
    jwt_issuer: str = "figura"

    google_oauth_client_id: str = ""
    # Used only for authorization-code exchange (GIS popup). Never expose to the SPA.
    google_oauth_client_secret: str = ""

    apple_client_id: str = ""
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_private_key: str = ""

    acs_connection_string: str = ""
    acs_email_sender: str = ""
    acs_sms_from: str = ""
    otp_stub: bool = True

    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    azure_openai_api_version: str = "2024-12-01-preview"
    azure_openai_deployment: str = "gpt-4.1"
    azure_openai_mini_deployment: str = "gpt-4.1-mini"
    azure_openai_embedding_deployment: str = "text-embedding-3-large"
    openai_stub: bool = True

    # Azure AI Foundry (OpenAI-compatible /openai/v1) — preferred when set
    foundry_endpoint: str = ""
    foundry_api_key: str = ""
    foundry_api_version: str = "2024-08-01-preview"
    foundry_deployment: str = "mistral-small-2503"
    foundry_fallback_endpoint: str = ""
    foundry_fallback_api_key: str = ""
    foundry_fallback_api_version: str = "2024-08-01-preview"
    foundry_fallback_deployment: str = "DeepSeek-V4-Pro"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"

    vertex_project_id: str = ""
    vertex_locations: str = (
        "europe-north1,europe-west1,europe-west4,"
        "europe-west8,europe-west9,europe-southwest1"
    )
    google_application_credentials: str = ""
    tryon_stub: bool = True
    # fashn (default when stub off) | bria | vertex
    tryon_provider: str = "fashn"
    tryon_global_ceiling: int = 400

    fashn_api_key: str = ""
    fashn_api_base_url: str = "https://api.fashn.ai/v1"

    bria_api_token: str = ""
    bria_vto_endpoint: str = (
        "https://engine.prod.bria-api.com/v2/image/edit/product/virtual-tryon"
    )
    # B2 bakeoff setting: include short styling instruction
    bria_vto_use_instruction: bool = True

    size_api_base_url: str = (
        "https://figura-size-api.icydune-449f5173.northeurope.azurecontainerapps.io"
    )
    size_api_keys: str = ""
    size_api_stub: bool = False

    # Products API (vendor catalog). Prefer these over deprecated catalog_source_url.
    products_api_base_url: str = "http://4.223.119.47:8080"
    catalog_sites: str = (
        "www.johnells.se,www.na-kd.com|/sv,www.dedicatedbrand.com|/se"
    )
    # Deprecated: plain JSON array URL. Kept for backward compat only.
    catalog_source_url: str = ""

    # Azure AI Search — vectorized product catalog (enrich stack)
    azure_search_endpoint: str = (
        "https://search-catalog-product-description-vectors.search.windows.net"
    )
    azure_search_api_key: str = ""
    azure_search_index: str = "products-vectors"
    # Fallback chat agent when Search returns weak/empty hits
    catalog_shopping_agent_url: str = (
        "https://ca-catalog-shopping-agent.redstone-093c1968"
        ".swedencentral.azurecontainerapps.io"
    )
    # Min Search hits before falling back to shopping agent
    catalog_search_min_hits: int = 3

    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:privacy@figura.example"

    otel_exporter_otlp_endpoint: str = ""
    otel_service_name: str = "figura-api"

    @field_validator(
        "jwt_private_key",
        "jwt_public_key",
        "apple_private_key",
        mode="before",
    )
    @classmethod
    def _unescape_newlines(cls, v: object) -> object:
        if isinstance(v, str):
            return v.replace("\\n", "\n")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def size_api_key_list(self) -> list[str]:
        return [k.strip() for k in self.size_api_keys.split(",") if k.strip()]

    @property
    def vertex_location_list(self) -> list[str]:
        return [x.strip() for x in self.vertex_locations.split(",") if x.strip()]

    @property
    def use_service_bus(self) -> bool:
        return bool(self.service_bus_connection_string.strip())

    @property
    def docs_url(self) -> str | None:
        return "/docs" if self.app_env != "prod" else None

    @property
    def catalog_site_list(self) -> list[tuple[str, str | None]]:
        """Parse CATALOG_SITES as (host, optional_prefix) pairs.

        Entries: ``host`` or ``host|/prefix`` (comma-separated).
        """
        sites: list[tuple[str, str | None]] = []
        for raw in self.catalog_sites.split(","):
            entry = raw.strip()
            if not entry:
                continue
            if "|" in entry:
                host, prefix = entry.split("|", 1)
                host = host.strip()
                prefix = prefix.strip() or None
            else:
                host, prefix = entry, None
            if host:
                sites.append((host, prefix))
        return sites


@lru_cache
def get_settings() -> Settings:
    return Settings()
