"""Health check endpoint для Repository Analytics MCP сервера."""

import httpx
from typing import Dict, Any
from fastmcp import Context

from mcp_instance import mcp
from config import (
    GITHUB_API_BASE_URL,
    GITLAB_API_BASE_URL,
    GITHUB_API_TOKEN,
    GITLAB_API_TOKEN,
    API_TIMEOUT_SECONDS,
    logger,
)
try:
    from fastmcp import ToolResult
except ImportError:
    from tools.utils import ToolResult

from mcp.types import TextContent


async def check_github_api() -> Dict[str, Any]:
    """Проверяет доступность GitHub API."""
    try:
        headers = {}
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            response = await client.get(
                f"{GITHUB_API_BASE_URL}/rate_limit",
                headers=headers,
            )
            response.raise_for_status()
            return {
                "status": "healthy",
                "available": True,
                "rate_limit": response.json(),
            }
    except Exception as e:
        logger.error(f"GitHub API check failed: {e}")
        return {
            "status": "unhealthy",
            "available": False,
            "error": str(e),
        }


async def check_gitlab_api() -> Dict[str, Any]:
    """Проверяет доступность GitLab API."""
    try:
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            if GITLAB_API_TOKEN:
                response = await client.get(
                    f"{GITLAB_API_BASE_URL}/version",
                    headers=headers,
                )
                response.raise_for_status()
                return {
                    "status": "healthy",
                    "available": True,
                    "version": response.json(),
                }
            else:
                response = await client.head(f"{GITLAB_API_BASE_URL}", headers=headers)
                return {
                    "status": "healthy",
                    "available": True,
                    "note": "API доступен, но токен не настроен",
                }
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 401:
            logger.warning(f"GitLab API requires authentication: {e}")
            return {
                "status": "unhealthy",
                "available": False,
                "error": "Требуется GITLAB_API_TOKEN для доступа к API",
                "http_status": 401,
            }
        logger.error(f"GitLab API check failed: {e}")
        return {
            "status": "unhealthy",
            "available": False,
            "error": str(e),
            "http_status": e.response.status_code,
        }
    except Exception as e:
        logger.error(f"GitLab API check failed: {e}")
        return {
            "status": "unhealthy",
            "available": False,
            "error": str(e),
        }


@mcp.tool(name="health", description="Health check endpoint для проверки состояния сервера и зависимостей")
async def health_check(ctx: Context = None) -> ToolResult:
    """
    Health check endpoint для проверки состояния MCP сервера и доступности зависимостей.
    
    Returns:
        ToolResult с информацией о состоянии сервера и зависимостей (GitHub API, GitLab API)
    """
    if ctx:
        await ctx.info("Проверяю состояние сервера и зависимостей...")
    
    github_status = await check_github_api()
    gitlab_status = await check_gitlab_api()
    
    overall_status = "healthy"
    if not github_status["available"] or not gitlab_status["available"]:
        overall_status = "degraded"
    
    result_data = {
        "status": overall_status,
        "service": "repository-analytics-mcp",
        "dependencies": {
            "github_api": github_status,
            "gitlab_api": gitlab_status,
        },
    }
    
    if ctx:
        if overall_status == "healthy":
            await ctx.info("Все зависимости доступны")
        else:
            await ctx.info("Некоторые зависимости недоступны")
    
    formatted_text = f"**Статус сервера:** {overall_status}\n\n"
    formatted_text += f"**Сервис:** {result_data['service']}\n\n"
    formatted_text += "**Зависимости:**\n"
    
    for dep_name, dep_status in result_data["dependencies"].items():
        dep_status_text = dep_status.get("status", "unknown")
        formatted_text += f"- **{dep_name}**: {dep_status_text}\n"
        if not dep_status.get("available") and "error" in dep_status:
            error_msg = dep_status['error']
            if "401" in error_msg or "Unauthorized" in error_msg or "GITLAB_API_TOKEN" in error_msg:
                formatted_text += f"  - Ошибка: Требуется GITLAB_API_TOKEN для доступа к API\n"
                formatted_text += f"  - Решение: Установите переменную окружения GITLAB_API_TOKEN\n"
            else:
                formatted_text += f"  - Ошибка: {error_msg}\n"
    
    return ToolResult(
        content=[TextContent(type="text", text=formatted_text)],
        structured_content=result_data,
        meta={
            "tool_name": "health",
            "service": result_data["service"],
            "status": overall_status
        }
    )

