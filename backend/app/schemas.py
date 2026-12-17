import re
import ipaddress
from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, SecretStr, ConfigDict, field_validator
from urllib.parse import urlparse


# ---- Auth Schemas ----

class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1)
    email: Optional[str] = Field(None, max_length=255)


class AdminRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdminRecoveryResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_id: str = Field(..., pattern=r"^[0-9a-f]{32}$")
    otp: str = Field(..., pattern=r"^[0-9]{6}$", repr=False)
    new_password: SecretStr = Field(..., min_length=12, max_length=256)

    @field_validator("new_password")
    @classmethod
    def validate_recovery_password_strength(cls, v: SecretStr) -> SecretStr:
        raw = v.get_secret_value()
        if len(raw.strip()) < 12:
            raise ValueError("Password must contain at least 12 non-padding characters")
        if not any(c.isupper() for c in raw):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.islower() for c in raw):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(c.isdigit() for c in raw):
            raise ValueError("Password must contain at least one number")
        if not any(c in "!@#$%^&*()-_=+[]{}|;:,.<>?/`~" for c in raw):
            raise ValueError("Password must contain at least one special character")
        return v


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.islower() for c in v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one number")
        if not any(c in "!@#$%^&*()-_=+[]{}|;:,.<>?/`~" for c in v):
            raise ValueError("Password must contain at least one special character")
        return v


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=50)
    email: Optional[str] = Field(None, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=100)
    role: str = Field(default="operator")

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.islower() for c in v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one number")
        if not any(c in "!@#$%^&*()-_=+[]{}|;:,.<>?/`~" for c in v):
            raise ValueError("Password must contain at least one special character")
        return v


class UpdateUserRequest(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.islower() for c in v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one number")
        if not any(c in "!@#$%^&*()-_=+[]{}|;:,.<>?/`~" for c in v):
            raise ValueError("Password must contain at least one special character")
        return v


class UserResponse(BaseModel):
    id: int
    username: str
    email: Optional[str] = None
    display_name: str
    role: str
    is_active: bool
    must_change_password: bool = False
    last_login_at: Optional[datetime] = None
    failed_login_attempts: int = 0
    locked_until: Optional[datetime] = None
    mfa_enabled: bool = False
    created_at: datetime

    class Config:
        from_attributes = True


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    must_change_password: bool = False
    user: UserResponse


# ---- QR Schemas ----

class BulkGenerateRequest(BaseModel):
    quantity: int = Field(..., ge=1, le=5000)


class QRCodeResponse(BaseModel):
    id: int
    qr_id: str
    token: str
    status: str
    current_destination: Optional[str] = None
    current_business_name: Optional[str] = None
    current_tenant_id: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None
    redirect_url: Optional[str] = None
    created_at_ist: Optional[str] = None
    updated_at_ist: Optional[str] = None
    total_scans: Optional[int] = 0
    last_scanned_at_ist: Optional[str] = None

    class Config:
        from_attributes = True


class QRCodeListResponse(BaseModel):
    items: List[QRCodeResponse]
    total: int
    page: int
    per_page: int
    total_pages: int


# ---- Assignment Schemas ----

def _validate_destination_url_security(v: str) -> str:
    """Harden URL validation to permit public domains and public IPs while blocking SSRF/metadata/loopback/unsafe schemes."""
    if not v or not isinstance(v, str):
        raise ValueError("Destination URL must be a non-empty string")
    v = v.strip()
    if any(c.isspace() for c in v):
        raise ValueError("URL cannot contain whitespace")
    parsed = urlparse(v)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("Only HTTP and HTTPS URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("URLs with embedded credentials are not allowed")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Invalid URL: missing domain or hostname")
    
    # Check if hostname is an IP address
    try:
        ip = ipaddress.ip_address(hostname)
        if ip.is_loopback:
            raise ValueError(f"Loopback IP address '{hostname}' is not permitted")
        if ip.is_link_local:
            raise ValueError(f"Link-local / cloud metadata IP address '{hostname}' is not permitted")
        if ip.is_unspecified:
            raise ValueError(f"Unspecified IP address '{hostname}' is not permitted")
        if str(ip) in {"169.254.169.254", "0.0.0.0"}:
            raise ValueError(f"Destination IP '{hostname}' is not permitted")
    except ValueError as e:
        if "not permitted" in str(e):
            raise
        # Not a valid IP, so it must be a regular domain/hostname
        if not re.match(r"^[a-zA-Z0-9.-]+$", hostname):
            raise ValueError("Invalid hostname: contains disallowed characters")
        if hostname.startswith(".") or hostname.endswith(".") or ".." in hostname:
            raise ValueError("Invalid hostname: improper domain structure")
    return v


class AssignRequest(BaseModel):
    business_name: str = Field(..., min_length=1, max_length=200)
    destination_url: str = Field(..., min_length=1)
    notes: Optional[str] = None
    expiry_date: Optional[datetime] = None
    tenant_id: Optional[str] = Field(None, max_length=100)
    product_type: Optional[str] = Field("review_manager", max_length=50)
    table_number: Optional[str] = Field(None, max_length=50)

    @field_validator("destination_url")
    @classmethod
    def validate_url(cls, v):
        return _validate_destination_url_security(v)


class BulkAssignRequest(BaseModel):
    qr_ids: List[str] = Field(..., min_length=1)
    business_name: str = Field(..., min_length=1, max_length=200)
    destination_url: str = Field(..., min_length=1)
    notes: Optional[str] = None
    expiry_date: Optional[datetime] = None

    @field_validator("destination_url")
    @classmethod
    def validate_url(cls, v):
        return _validate_destination_url_security(v)


class BulkAssignResponse(BaseModel):
    success: bool
    assigned_count: int
    assigned_ids: List[str]
    failed_ids: List[str] = []
    message: str


class ReassignRequest(BaseModel):
    business_name: str = Field(..., min_length=1, max_length=200)
    destination_url: str = Field(..., min_length=1)
    notes: Optional[str] = None
    expiry_date: Optional[datetime] = None
    tenant_id: Optional[str] = Field(None, max_length=100)
    product_type: Optional[str] = Field("review_manager", max_length=50)
    table_number: Optional[str] = Field(None, max_length=50)
    confirm_reassignment: bool = Field(..., description="Must be True to confirm reassignment")

    @field_validator("destination_url")
    @classmethod
    def validate_url(cls, v):
        return _validate_destination_url_security(v)


class AssignmentResponse(BaseModel):
    id: int
    qr_code_id: int
    business_name: str
    destination_url: str
    notes: Optional[str] = None
    tenant_id: Optional[str] = None
    product_type: Optional[str] = None
    table_number: Optional[str] = None
    is_active: bool
    assigned_by: int
    assigned_by_name: Optional[str] = None
    assigned_at: datetime
    deactivated_at: Optional[datetime] = None
    deactivated_by: Optional[int] = None
    deactivated_by_name: Optional[str] = None
    expiry_date: Optional[datetime] = None

    class Config:
        from_attributes = True


class AssignmentHistoryResponse(BaseModel):
    qr_id: str
    qr_status: str
    assignments: List[AssignmentResponse]


# ---- QR Resolve (Public) ----

class QRResolveResponse(BaseModel):
    status: str
    qr_id: Optional[str] = None
    destination_url: Optional[str] = None
    business_name: Optional[str] = None
    tenant_id: Optional[str] = None
    message: Optional[str] = None


# ---- Analytics ----

class AnalyticsOverview(BaseModel):
    total_qr_codes: int
    unassigned: int
    active: int
    disabled: int
    retired: int
    assigned: Optional[int] = 0
    total_scans: int
    scans_today: int
    scans_yesterday: Optional[int] = 0
    scans_this_week: int
    scans_this_month: int
    custom_range_scans: Optional[int] = None
    never_scanned_count: Optional[int] = 0
    not_scanned_30d_count: Optional[int] = 0
    total_businesses: Optional[int] = 0
    timezone: Optional[str] = "Asia/Kolkata"
    timezone_offset: Optional[str] = "+05:30"


class ScanEventResponse(BaseModel):
    id: int
    qr_code_id: int
    qr_id: Optional[str] = None
    scanned_at: datetime
    scanned_at_ist: Optional[str] = None
    result_type: str
    attributed_client: Optional[str] = None
    ip_address: Optional[str] = None

    class Config:
        from_attributes = True


class ScanListResponse(BaseModel):
    items: List[ScanEventResponse]
    total: int
    page: int
    per_page: int


# ---- Print Schemas ----

class PrintRequest(BaseModel):
    qr_ids: List[int] = Field(..., min_length=1)
    qr_size_mm: int = Field(default=30, ge=15, le=80)
    show_labels: bool = True
    show_logo: bool = False
    page_margin_mm: int = Field(default=10, ge=5, le=30)
    spacing_mm: int = Field(default=5, ge=2, le=20)


class PrintStudioRequest(BaseModel):
    quantity: Optional[int] = Field(default=None, ge=1, le=2000)
    qr_ids: Optional[List[int]] = None
    qr_size_mm: int = Field(default=30, ge=15, le=80)
    show_labels: bool = True
    company_name: Optional[str] = "INTERNAL QR MANAGEMENT"
    header_text: Optional[str] = "OFFICIAL ASSET STICKERS • DO NOT DISCARD"
    footer_text: Optional[str] = "Scan with internal system camera to activate or reassign"
    page_margin_mm: int = Field(default=10, ge=5, le=30)
    spacing_mm: int = Field(default=5, ge=2, le=20)
    custom_rows: Optional[int] = Field(default=None, ge=1, le=20)
    custom_cols: Optional[int] = Field(default=None, ge=1, le=10)
    unassigned_only: bool = True


class PrintStudioPreviewResponse(BaseModel):
    total_qrs: int
    unassigned_available: int
    qr_size_mm: int
    cols: int
    rows: int
    qrs_per_page: int
    total_pages: int
    page_margin_mm: int
    spacing_mm: int
    company_name: Optional[str] = None
    header_text: Optional[str] = None
    footer_text: Optional[str] = None
    sample_qrs: List[dict] = []


class QRInventoryStats(BaseModel):
    total: int
    unassigned: int
    active: int
    disabled: int
    retired: int


class AuditLogResponse(BaseModel):
    id: int
    user_id: Optional[int] = None
    username: Optional[str] = None
    action: str
    entity_type: str
    entity_id: Optional[int] = None
    details: Optional[str] = None
    status: str = "success"
    ip_address: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AuditLogListResponse(BaseModel):
    items: List[AuditLogResponse]
    total: int
    page: int
    per_page: int
    total_pages: int


# ---- Client-Wise QR Usage & Management Schemas ----

class ClientSummaryCardResponse(BaseModel):
    total_clients: int
    total_qr_codes: int
    active_qr_codes: int
    disabled_qr_codes: int
    retired_qr_codes: int
    qr_codes_without_recent_usage: int


class ClientListItemResponse(BaseModel):
    client_name: str
    total_qr_codes: int
    active_qr_codes: int
    disabled_qr_codes: int
    retired_qr_codes: int
    total_scans: int
    last_scanned_at: Optional[datetime] = None
    last_scanned_at_ist: Optional[str] = None
    never_scanned_count: int
    not_scanned_30d_count: int


class ClientListResponse(BaseModel):
    items: List[ClientListItemResponse]
    total: int
    page: int
    per_page: int
    total_pages: int
    summary: ClientSummaryCardResponse


class ClientQRDetailResponse(BaseModel):
    id: int
    qr_id: str
    token: str
    client_name: str
    destination_url: Optional[str] = None
    status: str
    total_scans: int
    scans_7d: int
    scans_30d: int
    last_scanned_at: Optional[datetime] = None
    created_at: datetime
    last_status_change: Optional[datetime] = None
    is_never_scanned: bool
    is_not_used_30d: bool

    class Config:
        from_attributes = True


class ClientDetailResponse(BaseModel):
    client_name: str
    total_qr_codes: int
    active_qr_codes: int
    disabled_qr_codes: int
    retired_qr_codes: int
    total_scans: int
    scans_7d: int
    scans_30d: int
    last_scanned_at: Optional[datetime] = None
    never_scanned_count: int
    not_scanned_30d_count: int
    items: List[ClientQRDetailResponse]


# ---- Stage 2B: M2M Integration Schemas ----

class InternalAllocateRequest(BaseModel):
    product_type: str = Field(..., description="Target product: 'review_manager' or 'digital_card'")
    destination_url: str = Field(..., description="Target tenant product destination URL")
    business_name: str = Field(..., min_length=1, max_length=200)
    table_number: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = Field(None, max_length=500)
    idempotency_key: Optional[str] = Field(None, max_length=128)


class InternalAllocateResponse(BaseModel):
    qr_id: str
    token: str
    redirect_url: str
    destination_url: str
    business_name: str
    tenant_id: str
    product_type: str
    table_number: Optional[str] = None
    status: str
    assigned_at: datetime
    is_idempotent_replay: bool = False


class InternalDeactivateRequest(BaseModel):
    qr_id: Optional[str] = Field(None, description="Specific QR ID to deactivate. If omitted, deactivates all active tenant QRs.")
    product_type: Optional[str] = Field(None, description="Optional product filter if deactivating all.")
    reason: Optional[str] = Field("Tenant deactivation", max_length=255)


class InternalDeactivateResponse(BaseModel):
    tenant_id: str
    deactivated_count: int
    deactivated_qr_ids: List[str]
    message: str


class InternalReassignRequest(BaseModel):
    qr_id: str = Field(..., description="QR ID to reassign (e.g. 'QR-000001')")
    new_destination_url: str = Field(..., description="New target destination URL")
    business_name: Optional[str] = Field(None, max_length=200)
    product_type: Optional[str] = Field(None, max_length=50)
    table_number: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = Field(None, max_length=500)
    idempotency_key: Optional[str] = Field(None, max_length=128)


class InternalTenantQRItem(BaseModel):
    qr_id: str
    token: str
    redirect_url: str
    destination_url: Optional[str] = None
    business_name: Optional[str] = None
    tenant_id: Optional[str] = None
    product_type: Optional[str] = None
    table_number: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: Optional[datetime] = None


class InternalTenantQRListResponse(BaseModel):
    tenant_id: str
    items: List[InternalTenantQRItem]
    total: int
    page: int
    per_page: int
    total_pages: int


class ClientBulkActionRequest(BaseModel):
    qr_ids: List[str] = Field(..., min_length=1, description="List of QR IDs to apply action to")
    confirmation: bool = Field(..., description="Must be True to confirm bulk action")


class ClientBulkActionResponse(BaseModel):
    client_name: str
    action: str
    requested_count: int
    affected_count: int
    affected_qr_ids: List[str]
    skipped_count: int
    message: str


class ClientAnalyticsResponse(BaseModel):
    client_name: str
    date_range_days: int
    daily_scans: List[Dict[str, Any]]
    weekly_scans: List[Dict[str, Any]]
    monthly_scans: List[Dict[str, Any]]
    most_used_qrs: List[Dict[str, Any]]
    least_used_qrs: List[Dict[str, Any]]
    no_scan_qrs: List[Dict[str, Any]]
    declining_qrs: List[Dict[str, Any]]


# ---- Global Search Schemas ----

class SearchQRResult(BaseModel):
    id: int
    qr_id: str
    token: str
    status: str
    current_business_name: Optional[str] = None
    current_destination: Optional[str] = None


class SearchClientResult(BaseModel):
    client_name: str
    total_qrs: int
    active_qrs: int


class GlobalSearchResponse(BaseModel):
    query: str
    total_matches: int
    qr_codes: List[SearchQRResult]
    clients: List[SearchClientResult]


# ---- Inventory Cleanup Schemas ----

class TestQRsCleanupResponse(BaseModel):
    success: bool
    already_cleaned: bool = False
    cleaned_count: int
    cleaned_qr_ids: List[str]
    message: str
