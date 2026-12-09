import os
from contextvars import ContextVar
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any

# Load environment variables from .env (optional)
load_dotenv()

class AISettings(BaseModel):
    active_provider: str = os.getenv("ACTIVE_PROVIDER", "google")  # "google", "azure", "aws", "openai"
    
    # Google AI Studio / GCP Gemini / Vertex AI
    google_api_key: Optional[str] = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
    google_endpoint: Optional[str] = os.getenv("GOOGLE_AI_ENDPOINT", "https://generativelanguage.googleapis.com")
    google_model: str = os.getenv("GOOGLE_MODEL", os.getenv("GEMINI_MODEL", "gemini-2.5-flash"))
    google_temperature: float = 0.2
    # Sign-in with the Google Cloud CLI instead of an API key: Gemini through Vertex AI in this project and region
    google_project: Optional[str] = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    google_location: Optional[str] = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")
    
    # Microsoft Azure OpenAI
    azure_endpoint: Optional[str] = os.getenv("AZURE_OPENAI_ENDPOINT", "")
    azure_api_key: Optional[str] = os.getenv("AZURE_OPENAI_API_KEY", "")
    azure_deployment: str = os.getenv("AZURE_OPENAI_DEPLOYMENT", os.getenv("AZURE_DEPLOYMENT", "gpt-4o"))
    azure_api_version: str = os.getenv("AZURE_OPENAI_API_VERSION", "2024-06-01")
    azure_temperature: float = 0.2
    
    # Amazon Web Services (AWS Bedrock)
    aws_region: str = os.getenv("AWS_DEFAULT_REGION", "us-east-1")
    aws_access_key_id: Optional[str] = os.getenv("AWS_ACCESS_KEY_ID", "")
    aws_secret_access_key: Optional[str] = os.getenv("AWS_SECRET_ACCESS_KEY", "")
    aws_session_token: Optional[str] = os.getenv("AWS_SESSION_TOKEN", "")
    aws_model_id: str = os.getenv("AWS_MODEL_ID", "anthropic.claude-3-5-sonnet-20240620-v1:0")
    
    # Custom / OpenAI-Compatible Endpoint
    openai_endpoint: Optional[str] = os.getenv("OPENAI_ENDPOINT", "https://api.openai.com/v1")
    openai_api_key: Optional[str] = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o")

# The shared settings (also the fallback for a user who has not chosen a provider of their own)
global_settings = AISettings()

# The settings of the signed-in user for the request being handled. Set per request by the web server.
_request_settings: ContextVar[Optional[AISettings]] = ContextVar("ai_settings", default=None)


def get_settings() -> AISettings:
    return _request_settings.get() or global_settings


def update_settings(new_settings: AISettings) -> AISettings:
    global global_settings
    global_settings = new_settings
    return global_settings


def use_settings(settings: Optional[AISettings]):
    """Make `settings` the ones in force for the current request. Returns a token for reset_settings."""
    return _request_settings.set(settings)


def reset_settings(token) -> None:
    _request_settings.reset(token)
