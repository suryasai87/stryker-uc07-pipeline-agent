"""Settings, read once from the environment (app.yaml / bundle env on Apps, scripts/run_local.sh locally).

On Databricks Apps the SDK profile is left unset (the runtime injects the app service principal's
DATABRICKS_CLIENT_ID / DATABRICKS_CLIENT_SECRET); locally ``UC07_PROFILE`` selects a CLI profile.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from functools import lru_cache


def _env(name: str, default: str = "") -> str:
    v = os.environ.get(name)
    return v.strip() if v and v.strip() else default


@dataclass(frozen=True)
class Settings:
    app_name: str
    catalog: str
    schema: str
    warehouse_id: str
    lakebase_project: str
    lakebase_branch: str
    lakebase_endpoint: str
    lakebase_database: str
    pg_schema: str
    llm_endpoint: str
    small_llm_endpoint: str
    bootstrap_admins: tuple[str, ...]
    confirm_key: str
    lineage_job_id: str
    host: str
    profile: str
    local_user: str
    on_databricks_apps: bool
    allow_mutations: bool
    agent_max_tool_calls: int = 14
    agent_max_turns: int = 10
    extra: dict = field(default_factory=dict)

    @property
    def fq_schema(self) -> str:
        return f"{self.catalog}.{self.schema}"

    @property
    def endpoint_path(self) -> str:
        return f"projects/{self.lakebase_project}/branches/{self.lakebase_branch}/endpoints/{self.lakebase_endpoint}"

    @property
    def volume_root(self) -> str:
        return f"/Volumes/{self.catalog}/{self.schema}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    on_apps = bool(os.environ.get("DATABRICKS_APP_NAME"))
    host = _env("DATABRICKS_HOST")
    if host and not host.startswith("http"):
        host = f"https://{host}"
    admins = tuple(sorted({a.strip().lower() for a in _env("UC07_BOOTSTRAP_ADMINS").split(",") if "@" in a}))
    return Settings(
        app_name=_env("UC07_APP_NAME", "stryker-uc07-pipeline-agent"),
        catalog=_env("UC07_CATALOG", "serverless_stable_bico5u_catalog"),
        schema=_env("UC07_SCHEMA", "stryker_uc07_pipeline_agent"),
        warehouse_id=_env("UC07_WAREHOUSE_ID"),
        lakebase_project=_env("UC07_LAKEBASE_PROJECT", "stryker-demo"),
        lakebase_branch=_env("UC07_LAKEBASE_BRANCH", "production"),
        lakebase_endpoint=_env("UC07_LAKEBASE_ENDPOINT", "primary"),
        lakebase_database=_env("UC07_LAKEBASE_DATABASE", "databricks_postgres"),
        pg_schema=_env("UC07_PG_SCHEMA", "stryker_uc07_pipeline_agent"),
        llm_endpoint=_env("UC07_LLM_ENDPOINT", "databricks-claude-sonnet-5"),
        small_llm_endpoint=_env("UC07_SMALL_LLM_ENDPOINT", "databricks-claude-haiku-5-5"),
        bootstrap_admins=admins,
        confirm_key=_env("UC07_CONFIRM_KEY"),
        lineage_job_id=_env("UC07_LINEAGE_JOB_ID"),
        host=host.rstrip("/"),
        profile=_env("UC07_PROFILE"),
        local_user=_env("UC07_LOCAL_USER").lower(),
        on_databricks_apps=on_apps,
        allow_mutations=_env("UC07_ALLOW_MUTATIONS", "true").lower() != "false",
    )


_client_lock = threading.Lock()
_client = None


def workspace_client():
    """One WorkspaceClient per process: env auth on Apps, the CLI profile locally."""
    global _client
    with _client_lock:
        if _client is None:
            from databricks.sdk import WorkspaceClient

            s = get_settings()
            _client = WorkspaceClient(profile=s.profile) if (s.profile and not s.on_databricks_apps) else WorkspaceClient()
        return _client


def workspace_host() -> str:
    s = get_settings()
    if s.host:
        return s.host
    try:
        return (workspace_client().config.host or "").rstrip("/")
    except Exception:  # noqa: BLE001 - links degrade to names only
        return ""
