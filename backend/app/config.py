"""Runtime configuration, read from SUBSYNCLAB_* environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUBSYNCLAB_", env_file=".env", extra="ignore")

    # Directories the library browser may expose. Anything outside is rejected.
    media_roots: list[Path] = Field(default_factory=lambda: [Path("/media")])
    # Persistent state: SQLite database, uploaded subtitles, job history.
    data_dir: Path = Path("./data")
    # Per-job working directories. Upstream writes temp files next to its
    # inputs, so every job runs inside its own scratch directory.
    scratch_dir: Path | None = None

    # Where suba (a separate pip --target install, because its top-level `main`
    # module would clash with upstream's `main` package) lives.
    suba_dir: Path = Path("/opt/suba")

    # Built frontend (frontend/dist). Defaults to the repo checkout's build.
    static_dir: Path | None = None

    max_concurrent_jobs: int = Field(default=1, ge=1)
    job_ttl_hours: int = Field(default=72, ge=1)
    log_level: str = "INFO"

    host: str = "0.0.0.0"
    port: int = 8080

    # Optional HTTP Basic auth for everything except /api/health. Set both or neither.
    auth_user: str | None = None
    auth_password: SecretStr | None = None

    max_subtitle_upload_bytes: int = 5 * 1024 * 1024

    @model_validator(mode="after")
    def _auth_is_complete(self) -> "Settings":
        if bool(self.auth_user) != bool(self.auth_password and self.auth_password.get_secret_value()):
            raise ValueError("set both SUBSYNCLAB_AUTH_USER and SUBSYNCLAB_AUTH_PASSWORD, or neither")
        return self

    @property
    def effective_static_dir(self) -> Path:
        return self.static_dir or Path(__file__).resolve().parents[2] / "frontend" / "dist"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "subsynclab.sqlite3"

    @property
    def effective_scratch_dir(self) -> Path:
        return self.scratch_dir or (self.data_dir / "scratch")


@lru_cache
def get_settings() -> Settings:
    return Settings()
