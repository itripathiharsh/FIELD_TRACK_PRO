import json
import warnings
from typing import Annotated, List

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    app_name: str = "FieldTrack Pro API"
    environment: str = "dev"
    api_v1_prefix: str = "/api/v1"
    debug: bool = True

    # Database (required — no silent fallback in production)
    # Runtime connection: a least-privilege application role (see
    # docs/SECRET_ROTATION.md). It deliberately cannot alter schema, and cannot
    # UPDATE or DELETE audit rows (FT-032).
    database_url: str

    # Schema migrations need table ownership, which the application role does
    # not have. Alembic uses this URL when set, otherwise falls back to
    # database_url (fine for a developer machine that still owns the schema).
    migration_database_url: str | None = None

    # JWT
    jwt_secret: str
    jwt_access_token_expiry_minutes: int = 15
    jwt_refresh_token_expiry_days: int = 7

    # Reuse of an already-rotated refresh token within this many seconds of
    # its own rotation is treated as a benign duplicate (two browser tabs or
    # a client retry racing the same token) rather than theft: no account-wide
    # revoke, just another valid rotation issued. Reuse older than this is
    # still treated as theft. Kept short - this is about tolerating a race,
    # not widening the window a genuinely stolen token can be replayed in.
    refresh_reuse_grace_seconds: int = 10

    # P1-2: dedicated secret for signing media presigned-URL tokens
    # (app/services/storage/local_provider.py), independent of jwt_secret.
    # Previously reused jwt_secret directly, so rotating either secret
    # unintentionally invalidated the other's trust boundary. No insecure
    # default is used in production - see _require_media_signing_secret below.
    media_signing_secret: str | None = None

    # Storage Provider ("LOCAL" or "MINIO")
    storage_provider: str = "LOCAL"
    media_storage_path: str = "media_storage"

    # MinIO (defaults provided to avoid strict failures in dev/test)
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin"
    minio_bucket: str = "fieldtrackpro-dev"
    minio_secure: bool = False
    minio_region: str | None = None  # e.g. "auto" (Cloudflare R2), "ap-south-1" (AWS S3)

    # Live outlet proof (photo + GPS captured together). All values are overridable via env.
    outlet_proof_max_accuracy_m: float = 30.0          # reject GPS fixes worse than this
    outlet_proof_max_age_seconds: int = 180            # captured_at must be this fresh (live capture)
    outlet_proof_future_tolerance_seconds: int = 60    # device clock skew allowed into the future
    outlet_proof_confirm_radius_m: float = 50.0        # within this of the verified pin = CONFIRMATION
    outlet_proof_max_image_bytes: int = 10 * 1024 * 1024
    outlet_proof_max_dimension_px: int = 1600          # stored longest side
    outlet_proof_jpeg_quality: int = 82
    outlet_proof_signed_url_minutes: int = 10
    outlet_proof_unattached_ttl_hours: int = 48        # unattached (new-outlet) proofs expire after this
    # New-outlet submissions by an EMPLOYEE must carry an outlet_proof_id (422 OUTLET_PROOF_REQUIRED).
    # Set False for backward compatibility with clients that predate live outlet proof.
    outlet_proof_required_for_new_outlet: bool = True
    # >= 2 enables auto-verification: N distinct employees on N distinct IST dates with PENDING
    # INITIAL proofs inside the confirm radius (accuracy <= auto_verify_max_accuracy_m). 0 = off.
    outlet_proof_auto_verify_min_agreeing: int = 0
    outlet_proof_auto_verify_max_accuracy_m: float = 20.0
    # Business rule: the FIRST valid photo+GPS proof of an outlet that has no location at all is accepted at once
    # (employees register the initial pins; almost no outlet has GPS yet). Later proofs never are: a different
    # place is a CHANGE_REQUEST for the admin. Set False to send first proofs to admin review instead.
    outlet_proof_first_location_auto_accept: bool = True
    # 3.5: a NEW shop submitted from the field with its first live photo + GPS (auto-accepted above) is approved at
    # once as a live outlet (same rule as an existing outlet's first location). It still goes to admin review when the
    # officer overrode a duplicate warning, or a duplicate appeared meanwhile. Set False to review every new shop.
    new_outlet_auto_approve_with_proof: bool = True
    # 3.4 reliable uploads: a photo that reaches the server AFTER the live window (outlet_proof_max_age_seconds),
    # because it waited in the phone's retry queue on a slow or absent network, is still stored (never thrown away)
    # up to this age, but is NEVER auto-accepted/confirmed: it waits for admin review with upload_delay_s set.
    # 0 = old behaviour (422 OUTLET_PROOF_STALE_CAPTURE for anything older than the live window).
    outlet_proof_late_upload_max_age_hours: int = 72

    # 3.4 visit check-out reminders: the phone asks "Are you still at the outlet?" this often while a visit is
    # checked in; the server returns the next reminder time based on it.
    checkout_reminder_interval_minutes: int = 20
    # Check-out is allowed anywhere (no geofence). These only label the recorded GPS: worse than this accuracy is
    # POOR_ACCURACY; the outlet radius used for OUTSIDE_RADIUS labelling is the existing check-in radius.
    checkout_poor_accuracy_m: float = 100.0

    # 3.4 monitoring & alerts (app/services/monitoring_service.py). Thresholds are deliberately conservative.
    monitoring_enabled: bool = True
    monitoring_interval_minutes: int = 5
    monitoring_agent_heartbeat_warning_minutes: int = 30
    monitoring_agent_heartbeat_critical_minutes: int = 120
    monitoring_disk_warning_percent: float = 80.0
    monitoring_disk_critical_percent: float = 90.0
    monitoring_stale_visit_hours: float = 4.0            # checked in longer than this = stale visit
    monitoring_backup_max_age_hours: float = 30.0        # nightly job: older than this = missed backup
    monitoring_api_5xx_warning_count: int = 5            # 5xx responses in the last 15 minutes
    monitoring_api_5xx_critical_count: int = 25
    monitoring_upload_failure_warning_count: int = 5     # failed photo uploads in the last 60 minutes
    monitoring_upload_failure_critical_count: int = 20
    # Written by deploy/ovh-vps/scripts/backup.sh and healthcheck.sh (outside the app). Missing file = unknown.
    monitoring_state_dir: str = "/var/lib/fieldtrack/monitor"
    # Directory whose filesystem usage is checked (the media store); "/" is always checked too.
    monitoring_backup_dir: str = "/var/backups/fieldtrack"

    # Release 3.2: Tally is the source of truth for FOS assignment (the FOS of an outlet = the Tally ledger
    # group it sits in, mapped to an employee by an admin). Everything below is OFF / report-only by default so
    # that deploying the code changes no assignment: the reconciliation report and the group mapping work
    # regardless, assignments are only written once TALLY_FOS_SYNC_ENABLED=true.
    tally_fos_sync_enabled: bool = False
    # How the sync treats assignments that existed before it (source LEGACY / APP) on an outlet that has a Tally
    # ledger: REPORT_ONLY = keep a disagreeing one and flag the outlet CONFLICT; TALLY_WINS = Tally replaces it.
    tally_fos_legacy_policy: str = "REPORT_ONLY"
    # Release 3.3: offer admin per-outlet FOS changes to the Tally agent as ledger moves (alter the ledger's parent
    # group, nothing else). OFF by default: the agent in production cannot alter masters yet; the accountant moves the
    # ledger by hand and the next ledger sync confirms the change.
    tally_fos_writeback_enabled: bool = False
    # When true an EMPLOYEE sees only outlets assigned to them (plus their own visits), not every outlet of their
    # home territory / covered areas. Off by default (existing behaviour); turn on together with the sync.
    fos_assigned_only_scope: bool = False
    # Release 3.5: the client works only with the ACTIVE brand master (USHA, Zebronics, VU, Singer, RR). When false
    # (default) discontinued brands and outlets that belong only to them are shown nowhere: the "include discontinued
    # brands" history switch is ignored and their outlets leave every list. Records are kept, never deleted; set true
    # to bring the history view back.
    show_discontinued_brands: bool = False
    # Release 3.5: invoices stored before FieldTrack read the sale's brand sales ledger ("Sales VU") are asked again
    # through the agent's reconciliation (returned as "stale"; the agent re-reads that day from Tally and re-sends,
    # read-only). At most this many per reconciliation window, so Tally is never asked for a whole year at once.
    tally_sales_ledger_refresh_enabled: bool = True
    tally_sales_ledger_refresh_per_window: int = 300

    # CORS
    # Exact-match allow-list only (no wildcard / *.vercel.app regex - any
    # attacker can deploy to *.vercel.app). The default is local development
    # origins; production origins MUST come from CORS_ALLOWED_ORIGINS
    # (render.yaml).
    # Accepts a comma-separated string OR a JSON array in the environment
    # (NoDecode stops pydantic-settings pre-parsing it as JSON; see validator).
    cors_allowed_origins: Annotated[List[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
    ]

    # Refresh-token cookie. Web (Vercel) and API (Render) are different sites,
    # so production needs SameSite=None; Secure for the cookie to be sent on
    # cross-site fetch(credentials: include). Dev/test use Lax.
    refresh_cookie_samesite: str | None = None  # "lax" | "strict" | "none"; None = auto

    # Forced password change: when True, an authenticated employee whose
    # Employee.must_change_password flag is set gets 403 PASSWORD_CHANGE_REQUIRED on every
    # endpoint except /auth/me, /auth/logout, /auth/refresh and the change-password endpoints.
    # Default False so deploying this code cannot lock 30 staff out before clients ship the
    # change-password screen; render.yaml turns it on.
    enforce_password_change: bool = False
    # Lifetime of an admin-issued temporary password (admin "Reset Password"). After this the
    # temporary password is rejected at login and on every request; the admin must reset again.
    temp_password_expiry_minutes: int = Field(default=30, ge=5, le=1440)

    # Number of trusted reverse-proxy hops in front of the app (Render edge = 1). The client IP
    # for per-IP rate limits is the X-Forwarded-For entry that many hops from the RIGHT; entries
    # to its left are client-controlled and ignored. 0 = ignore X-Forwarded-For entirely.
    trusted_proxy_hops: int = 1

    # Hard cap on ANY request body (multipart upload or JSON incl. base64 signatures), rejected
    # with 413 before the body is parsed. The per-endpoint caps (10 MB images, 20 MB documents,
    # outlet_proof_max_image_bytes) are tighter and enforced while streaming (app/core/uploads.py).
    max_request_body_bytes: int = 30 * 1024 * 1024

    # Password-reset OTP keyed-hash secret. Falls back to a key derived from
    # JWT_SECRET (domain-separated) when unset.
    otp_hmac_secret: str | None = None

    # Release 2.2.0: first day of the LIVE financial year (= agent SYNC_FROM_DATE). Tally rows dated before it
    # are history: excluded from live screens and reporting periods (app/services/reporting_floor.py).
    tally_reporting_floor: str = "2026-04-01"

    # Twilio sender (was read by sms_service but never declared)
    twilio_from_number: str | None = None

    # Background jobs
    # Disabled in tests so a scheduled sweep cannot mutate fixture data while
    # an assertion is running (FT-021).
    enable_scheduler: bool = True

    # Mirrors the sync agent's own TALLY_WRITEBACK_ENABLED. When False (the
    # accountant keys receipts into Tally by hand), verifying a collection does
    # not enqueue a write-back job that no agent would ever process; the
    # collection is confirmed instead by linking it to the receipt the agent
    # imports from Tally (payment_reconciliation_service).
    tally_writeback_enabled: bool = False

    # Firebase
    firebase_credentials_path: str = ""

    # Geocoding
    # Provider: "nominatim" (free, no API key) or "google" (requires API key)
    geocoding_provider: str = "nominatim"
    geocoding_base_url: str | None = None
    geocoding_user_agent: str = "FieldTrackPro/1.0"
    google_geocoding_api_key: str | None = None

    # Email / SMTP
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str = "noreply@fieldtrackpro.com"
    # Never send SMTP credentials over an unencrypted channel unless this is set (dev only;
    # ignored in production, where it is always treated as False).
    smtp_allow_insecure: bool = False

    # SMS Configuration
    sms_provider: str = "mock"  # "mock" | "msg91" | "twilio" | "fast2sms"
    sms_api_key: str | None = None
    sms_sender_id: str | None = None
    sms_template_id: str | None = None
    twilio_account_sid: str | None = None
    twilio_auth_token: str | None = None
    allow_mock_communications: bool = False
    # Explicit local-dev opt-in to print password-reset OTPs to the console
    # (also requires ENVIRONMENT in dev/test and DEBUG=true). Never set in prod.
    dev_print_otp: bool = False
    # Organization Profile & Identity
    organization_name: str = "SGRG Services Private Limited"
    organization_hub: str = "Kanpur Central, Uttar Pradesh"
    organization_divisions: str = "Telecom Distribution (11001–11020) & Consumer Electronics (11021–11030)"
    organization_contact_email: str = "contact@sgrgservices.com"
    organization_contact_phone: str = "+91 98390 11015"
    organization_gstin: str = "09AAECS1234F1Z5"
    organization_timezone: str = "Asia/Kolkata (IST, UTC+5:30)"
    organization_currency: str = "INR (₹)"

    @field_validator("database_url", "migration_database_url", mode="before")
    @classmethod
    def _ensure_asyncpg_driver(cls, v: str | None) -> str | None:
        if not v or not isinstance(v, str):
            return v
        if v.startswith("postgres://"):
            v = v.replace("postgres://", "postgresql+asyncpg://", 1)
        elif v.startswith("postgresql://") and not v.startswith("postgresql+asyncpg://"):
            v = v.replace("postgresql://", "postgresql+asyncpg://", 1)
        if "sslmode=" in v:
            v = v.replace("sslmode=require", "ssl=require").replace("sslmode=prefer", "ssl=prefer")
        return v

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _ensure_cors_list(cls, v: list | str) -> list:
        """Accept a JSON array string, a comma-separated string, or a real list."""
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return []
            if raw.startswith("["):
                try:
                    parsed = json.loads(raw)
                except ValueError as exc:
                    raise ValueError("CORS_ALLOWED_ORIGINS looks like JSON but is not valid JSON") from exc
                return [str(o).strip() for o in parsed if str(o).strip()]
            return [o.strip() for o in raw.split(",") if o.strip()]
        return v

    @model_validator(mode="after")
    def _warn_production_cors(self) -> "Settings":
        """Warn (never fail) on risky production CORS configuration."""
        if self.environment == "production":
            bad = [o for o in self.cors_allowed_origins if o.strip() == "*"]
            local = [o for o in self.cors_allowed_origins if "localhost" in o or "127.0.0.1" in o]
            non_local = [o for o in self.cors_allowed_origins if o not in local]
            if bad:
                warnings.warn("CORS_ALLOWED_ORIGINS contains '*' in production", stacklevel=2)
            if not non_local:
                warnings.warn(
                    "CORS_ALLOWED_ORIGINS has only localhost origins in production; "
                    "the real web origin is probably missing",
                    stacklevel=2,
                )
        return self

    @model_validator(mode="after")
    def _require_media_signing_secret_in_production(self) -> "Settings":
        """
        P1-2: production must fail to start rather than silently sign media
        URLs with an insecure default (or, as before, with jwt_secret).
        Dev/test may fall back to a fixed, non-production placeholder that is
        never derived from jwt_secret, so the two secrets are independent
        even when a developer hasn't bothered to set one explicitly.
        """
        if self.environment == "production" and not self.media_signing_secret:
            raise ValueError(
                "MEDIA_SIGNING_SECRET must be set when ENVIRONMENT=production - "
                "refusing to start rather than fall back to an insecure default."
            )
        if not self.media_signing_secret:
            self.media_signing_secret = "dev-only-media-signing-secret-do-not-use-in-production"
        return self

    @model_validator(mode="after")
    def _validate_production_storage_config(self) -> "Settings":
        """
        Production hardening: reject default, placeholder, or predictable development
        credentials for MinIO when running in production.
        """
        if self.environment == "production" and self.storage_provider.upper() == "MINIO":
            insecure_defaults = {
                "minioadmin",
                "minio",
                "admin",
                "secret",
                "password",
                "default",
                "changeme",
                "test",
                "12345678",
                "accesskey",
                "secretkey",
            }

            access_key = (self.minio_access_key or "").strip()
            secret_key = (self.minio_secret_key or "").strip()
            endpoint = (self.minio_endpoint or "").strip().lower()
            bucket = (self.minio_bucket or "").strip().lower()

            if not access_key or access_key.lower() in insecure_defaults:
                raise ValueError(
                    "MINIO_ACCESS_KEY must be configured with a secure, non-default credential "
                    "when ENVIRONMENT=production and STORAGE_PROVIDER=MINIO."
                )

            if not secret_key or secret_key.lower() in insecure_defaults:
                raise ValueError(
                    "MINIO_SECRET_KEY must be configured with a secure, non-default credential "
                    "when ENVIRONMENT=production and STORAGE_PROVIDER=MINIO."
                )

            if not endpoint or "localhost" in endpoint or "127.0.0.1" in endpoint:
                raise ValueError(
                    "MINIO_ENDPOINT must point to a dedicated production storage host (not localhost) "
                    "when ENVIRONMENT=production and STORAGE_PROVIDER=MINIO."
                )

            if not bucket or bucket == "fieldtrackpro-dev" or "dev" in bucket:
                raise ValueError(
                    "MINIO_BUCKET must be configured with a production bucket name (not development default) "
                    "when ENVIRONMENT=production and STORAGE_PROVIDER=MINIO."
                )

        return self

    @model_validator(mode="after")
    def _validate_production_auth_communication_config(self) -> "Settings":
        """
        Production hardening: In production, mock SMS provider and unconfigured SMTP
        are rejected at startup to prevent silent communication failures or leaks.
        """
        if self.environment == "production" and not self.allow_mock_communications:
            if (self.sms_provider or "").strip().lower() == "mock":
                raise ValueError(
                    "SMS_PROVIDER cannot be 'mock' when ENVIRONMENT=production. "
                    "Configure a valid production SMS provider (msg91, twilio, fast2sms) and credentials."
                )
            if not self.smtp_host:
                raise ValueError(
                    "SMTP_HOST must be configured when ENVIRONMENT=production - "
                    "refusing to start with silent fallback to terminal mock email."
                )
        return self


settings = Settings()

