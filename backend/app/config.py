import os
from typing import Union, List
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="allow")

    APP_NAME: str = "Internal QR Management System"
    APP_VERSION: str = "1.0.0"
    
    # Base URL for QR codes - change in production
    BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8001")
    
    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./qr_system.db")
    
    # JWT Settings
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production-use-openssl-rand-hex-32")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480  # 8 hours
    
    # CORS
    CORS_ORIGINS: Union[List[str], str] = ["http://localhost:5173", "http://localhost:3000", "http://127.0.0.1:5173"]

    @field_validator("CORS_ORIGINS", mode="after")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            return [i.strip() for i in v.split(",") if i.strip()]
        return v
    
    # Rate Limiting
    RATE_LIMIT_AUTH: str = "5/minute"
    RATE_LIMIT_GENERAL: str = "60/minute"
    
    # QR Settings
    QR_TOKEN_LENGTH: int = 12  # Characters in the random token
    QR_DEFAULT_SIZE: int = 300  # pixels
    QR_DEFAULT_BORDER: int = 2
    
    # Environment
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    INITIAL_ADMIN_PASSWORD: str = os.getenv("INITIAL_ADMIN_PASSWORD", "")
    OPERATOR_CAN_ASSIGN: bool = os.getenv("OPERATOR_CAN_ASSIGN", "true").lower() != "false"
    ENABLE_RATE_LIMITING: bool = os.getenv("ENABLE_RATE_LIMITING", "true").lower() != "false"

    # Machine-to-Machine (M2M) Internal Integration Settings
    INTERNAL_SERVICE_ENABLED: bool = os.getenv("INTERNAL_SERVICE_ENABLED", "true").lower() in ("true", "1", "yes")
    INTERNAL_SERVICE_KEY: str = os.getenv("INTERNAL_SERVICE_KEY", "test-internal-service-key-for-m2m-integration-32chars")
    ALLOWED_DESTINATION_DOMAINS: Union[List[str], str] = os.getenv(
        "ALLOWED_DESTINATION_DOMAINS", "vrajaai.com,lvh.me,localhost"
    )

    @field_validator("ALLOWED_DESTINATION_DOMAINS", mode="after")
    @classmethod
    def assemble_allowed_destination_domains(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            return [i.strip().lower() for i in v.split(",") if i.strip()]
        return [i.strip().lower() for i in v if isinstance(i, str)]

    def validate_production_config(self):
        if self.ENVIRONMENT.lower() == "production":
            secret = (self.SECRET_KEY or "").strip()
            if not secret or secret == "dev-secret-key-change-in-production-use-openssl-rand-hex-32":
                raise ValueError(
                    "CRITICAL SECURITY CONFIGURATION ERROR: "
                    "Default development SECRET_KEY detected in production! "
                    "Generate a secure random secret (e.g. openssl rand -hex 32) and set SECRET_KEY in .env."
                )
            if len(secret) < 32:
                raise ValueError(
                    "CRITICAL SECURITY CONFIGURATION ERROR: "
                    "SECRET_KEY must be at least 32 characters in production."
                )
            if self.INITIAL_ADMIN_PASSWORD:
                init_pw = self.INITIAL_ADMIN_PASSWORD.strip()
                if init_pw == "admin123" or len(init_pw) < 12:
                    raise ValueError(
                        "CRITICAL SECURITY CONFIGURATION ERROR: "
                        "INITIAL_ADMIN_PASSWORD must be at least 12 characters and not 'admin123' in production."
                    )
            if self.INTERNAL_SERVICE_ENABLED:
                key = (self.INTERNAL_SERVICE_KEY or "").strip()
                if not key:
                    raise ValueError(
                        "CRITICAL SECURITY CONFIGURATION ERROR: "
                        "INTERNAL_SERVICE_KEY must be configured when INTERNAL_SERVICE_ENABLED is True in production!"
                    )
                if key == "test-internal-service-key-for-m2m-integration-32chars":
                    raise ValueError(
                        "CRITICAL SECURITY CONFIGURATION ERROR: "
                        "Default development INTERNAL_SERVICE_KEY detected in production! "
                        "Generate a secure random secret and configure INTERNAL_SERVICE_KEY in .env."
                    )



@lru_cache()
def get_settings():
    return Settings()
