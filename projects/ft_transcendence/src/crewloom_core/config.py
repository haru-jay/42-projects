"""Environment settings for the internal core service."""

from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: SecretStr
    capabilities: frozenset[str]
    # Accepted while upgrading credential JSON from the fourth contract.
    # Authorization uses the database assignments and registered repositories.
    pool_ids: frozenset[str] = frozenset()
    repository_ids: frozenset[str] = frozenset()
    resource_ids: frozenset[str] = frozenset()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CORE_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    database_url: SecretStr | None = None
    deletion_coordinator_database_url: SecretStr | None = None
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_credential_reference: str = "default"
    llm_max_input_bytes_per_operation: int = Field(default=4 * 1024 * 1024, gt=0)
    llm_max_output_tokens: int = Field(default=4096, gt=0)
    worker_max_automatic_attempts: int = Field(default=3, gt=0)
    service_key_provisioning: SecretStr | None = None
    service_key_backup: SecretStr | None = None
    worker_instance_id: str = Field(default="worker", min_length=1, max_length=128)
    worker_instance_ids: frozenset[str] = Field(default=frozenset({"worker"}), min_length=1)
    provisioning_org_ids: frozenset[str] = frozenset()
    service_key_membership_sync: SecretStr | None = None
    membership_sync_org_ids: frozenset[str] = frozenset()
    service_key_service_api: SecretStr | None = None
    service_key_session_manager: SecretStr | None = None
    session_manager_sessions: dict[UUID, frozenset[str]] = Field(default_factory=dict)
    service_key_repository_adapter: SecretStr | None = None
    service_key_worker: SecretStr | None = None
    phase_b_credentials: dict[str, ServiceGrant] = Field(default_factory=dict)
    phase_b_assignments_file: Path | None = None
    artifact_service_url: str | None = None
    artifact_access_key: SecretStr | None = None
    artifact_sanitized_write_key: SecretStr | None = None

    def with_current_assignments(self):
        if self.phase_b_assignments_file is None:
            raise FileNotFoundError("Phase B assignment file is not configured")
        assignments = TypeAdapter(dict[str, list[UUID]]).validate_json(self.phase_b_assignments_file.read_bytes())
        grants = {
            name: grant.model_copy(update={"resource_ids": frozenset(str(id_) for id_ in assignments.get(name, []))})
            for name, grant in self.phase_b_credentials.items()
        }
        return self.model_copy(update={"phase_b_credentials": grants})
