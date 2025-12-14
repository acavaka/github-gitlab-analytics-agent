"""Конфигурация для Repository Analytics MCP сервера."""

import os
import logging

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("repository_analytics_mcp")

GITHUB_API_BASE_URL = os.getenv("GITHUB_API_BASE_URL", "https://api.github.com")
GITHUB_API_TOKEN = os.getenv("GITHUB_API_TOKEN", "")

GITLAB_API_BASE_URL = os.getenv("GITLAB_API_BASE_URL", "https://gitlab.com/api/v4")
GITLAB_API_TOKEN = os.getenv("GITLAB_API_TOKEN", "")

MAX_REPOSITORIES = int(os.getenv("MAX_REPOSITORIES", "10"))
MAX_PERIOD_DAYS = int(os.getenv("MAX_PERIOD_DAYS", "365"))
DEFAULT_PERIOD_DAYS = int(os.getenv("DEFAULT_PERIOD_DAYS", "30"))

CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "300"))
ENABLE_CACHE = os.getenv("ENABLE_CACHE", "true").lower() == "true"

API_RETRY_ATTEMPTS = int(os.getenv("API_RETRY_ATTEMPTS", "3"))
API_RETRY_DELAY_SECONDS = float(os.getenv("API_RETRY_DELAY_SECONDS", "1.0"))
API_TIMEOUT_SECONDS = int(os.getenv("API_TIMEOUT_SECONDS", "30"))

