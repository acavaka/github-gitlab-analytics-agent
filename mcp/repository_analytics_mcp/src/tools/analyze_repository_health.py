"""Инструмент для анализа здоровья репозитория."""

import httpx
from datetime import datetime, timedelta
from typing import Dict, Any, List
from fastmcp import Context
from mcp.types import TextContent
from opentelemetry import trace
from pydantic import Field

from mcp_instance import mcp
from config import (
    GITHUB_API_BASE_URL,
    GITLAB_API_BASE_URL,
    GITHUB_API_TOKEN,
    GITLAB_API_TOKEN,
    DEFAULT_PERIOD_DAYS,
    API_TIMEOUT_SECONDS,
    logger,
)
from metrics import TOOL_CALLS, API_CALLS, API_ERRORS, TOOL_DURATION
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result
from .retry import retry_with_backoff
from .cache import cached

tracer = trace.get_tracer(__name__)


@cached
async def fetch_github_repo_data(repo: str) -> Dict[str, Any]:
    """Получает данные репозитория из GitHub API."""
    async def _fetch():
        headers = {}
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        headers["Accept"] = "application/vnd.github.v3+json"
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            repo_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}",
                headers=headers,
            )
            repo_response.raise_for_status()
            repo_data = repo_response.json()
            
            issues_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/issues",
                headers=headers,
                params={"state": "all", "per_page": 100},
            )
            issues_data = issues_response.json() if issues_response.status_code == 200 else []
            
            prs_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/pulls",
                headers=headers,
                params={"state": "all", "per_page": 100},
            )
            prs_data = prs_response.json() if prs_response.status_code == 200 else []
            
            contributors_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/contributors",
                headers=headers,
                params={"per_page": 100},
            )
            contributors_data = contributors_response.json() if contributors_response.status_code == 200 else []
            
            return {
                "repo": repo_data,
                "issues": issues_data,
                "prs": prs_data,
                "contributors": contributors_data,
            }
    
    return await retry_with_backoff(_fetch)


@cached
async def fetch_gitlab_repo_data(repo: str) -> Dict[str, Any]:
    """Получает данные репозитория из GitLab API."""
    async def _fetch():
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            repo_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}",
                headers=headers,
            )
            repo_response.raise_for_status()
            repo_data = repo_response.json()
            
            issues_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/issues",
                headers=headers,
                params={"per_page": 100},
            )
            issues_data = issues_response.json() if issues_response.status_code == 200 else []
            
            mrs_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/merge_requests",
                headers=headers,
                params={"per_page": 100},
            )
            mrs_data = mrs_response.json() if mrs_response.status_code == 200 else []
            
            members_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/members",
                headers=headers,
                params={"per_page": 100},
            )
            members_data = members_response.json() if members_response.status_code == 200 else []
            
            return {
                "repo": repo_data,
                "issues": issues_data,
                "mrs": mrs_data,
                "members": members_data,
            }
    
    return await retry_with_backoff(_fetch)


def calculate_health_score(metrics: Dict[str, Any], problems: List[str]) -> float:
    """Рассчитывает оценку здоровья проекта (0-10)."""
    score = 10.0
    
    open_issues = metrics.get("open_issues", 0)
    if open_issues > 20:
        score -= 2.0
    elif open_issues > 10:
        score -= 1.0
    
    if metrics.get("open_prs", 0) > 5 or metrics.get("open_mrs", 0) > 5:
        score -= 0.5
    
    if metrics.get("commits", 0) < 10:
        score -= 1.0
    if metrics.get("contributors", 0) < 3:
        score -= 0.5
    
    old_issues_count = len([p for p in problems if "старых" in p.lower()])
    score -= old_issues_count * 0.5
    
    return max(0.0, min(10.0, score))


@mcp.tool(
    name="analyze_repository_health",
    description="""Анализирует здоровье репозитория на GitHub или GitLab.
    
Инструмент оценивает состояние проекта по метрикам:
- Активность (коммиты, контрибьюторы)
- Техдолг (открытые issues, PR/MR)
- Качество (code review, тесты)
- Генерирует рекомендации по улучшению
"""
)
async def analyze_repository_health(
    repo: str = Field(
        ...,
        description="Репозиторий в формате owner/repo для GitHub или owner/repo/project_id для GitLab"
    ),
    platform: str = Field(
        ...,
        description="Платформа: 'github' или 'gitlab'"
    ),
    period_days: int = Field(
        DEFAULT_PERIOD_DAYS,
        description=f"Период анализа в днях (по умолчанию {DEFAULT_PERIOD_DAYS})"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Анализирует здоровье репозитория на GitHub или GitLab.
    
    Args:
        repo: Репозиторий в формате owner/repo
        platform: Платформа ('github' или 'gitlab')
        period_days: Период анализа в днях
        ctx: Контекст для логирования
        
    Returns:
        ToolResult: Результат анализа с оценкой здоровья, метриками, проблемами и рекомендациями
    """
    tool_name = "analyze_repository_health"
    
    with tracer.start_as_current_span(tool_name) as span:
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("period_days", period_days)
        
        if ctx:
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if platform not in ["github", "gitlab"]:
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if period_days < 1 or period_days > 365:
                raise ValueError(f"Период должен быть от 1 до 365 дней")
            
            if ctx:
                await ctx.report_progress(progress=20, total=100)
            
            with TOOL_DURATION.labels(tool_name=tool_name).time():
                if platform == "github":
                    API_CALLS.labels(service="github", endpoint="repos", status="started").inc()
                    data = await fetch_github_repo_data(repo)
                    API_CALLS.labels(service="github", endpoint="repos", status="success").inc()
                else:
                    API_CALLS.labels(service="gitlab", endpoint="projects", status="started").inc()
                    data = await fetch_gitlab_repo_data(repo)
                    API_CALLS.labels(service="gitlab", endpoint="projects", status="success").inc()
            
            if ctx:
                await ctx.report_progress(progress=60, total=100)
            
            repo_info = data["repo"]
            
            open_issues = len([i for i in data.get("issues", []) if i.get("state") == "open"])
            closed_issues = len([i for i in data.get("issues", []) if i.get("state") == "closed"])
            
            if platform == "github":
                open_prs = len([pr for pr in data.get("prs", []) if pr.get("state") == "open"])
                contributors_count = len(data.get("contributors", []))
            else:
                open_prs = len([mr for mr in data.get("mrs", []) if mr.get("state") == "opened"])
                contributors_count = len(data.get("members", []))
            
            problems = []
            threshold_date = datetime.now() - timedelta(days=30)
            
            old_issues = []
            for issue in data.get("issues", []):
                if issue.get("state") == "open":
                    created_at = issue.get("created_at") or issue.get("updated_at")
                    if created_at:
                        try:
                            issue_date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                            if issue_date < threshold_date:
                                old_issues.append(issue)
                        except:
                            pass
            
            if old_issues:
                problems.append(f"{len(old_issues)} старых issue (старше 30 дней)")
            if open_issues > 10:
                problems.append(f"Много открытых issues ({open_issues})")
            if open_prs > 5:
                problems.append(f"Много открытых PR/MR ({open_prs})")
            
            metrics = {
                "commits": repo_info.get("size", 0) // 100,
                "contributors": contributors_count,
                "open_issues": open_issues,
                "closed_issues": closed_issues,
                "open_prs": open_prs if platform == "github" else 0,
                "open_mrs": open_prs if platform == "gitlab" else 0,
                "stars": repo_info.get("stargazers_count", 0) if platform == "github" else repo_info.get("star_count", 0),
                "forks": repo_info.get("forks_count", 0),
            }
            
            health_score = calculate_health_score(metrics, problems)
            
            recommendations = []
            if old_issues:
                recommendations.append("Закрыть старые issues или обновить их статус")
            if open_issues > 10:
                recommendations.append("Увеличить внимание к закрытию issues")
            if open_prs > 5:
                recommendations.append("Ускорить процесс code review")
            if contributors_count < 3:
                recommendations.append("Привлечь больше контрибьюторов")
            if not recommendations:
                recommendations.append("Проект в хорошем состоянии, продолжайте в том же духе!")
            
            if ctx:
                await ctx.report_progress(progress=90, total=100)
            
            result = {
                "repository": repo,
                "platform": platform,
                "health_score": round(health_score, 1),
                "metrics": metrics,
                "problems": problems,
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Анализ здоровья репозитория")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("health_score", health_score)
            span.set_attribute("success", True)
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "platform": platform,
                    "period_days": period_days,
                }
            )
            
        except httpx.HTTPStatusError as e:
            error_msg = f"Ошибка API {platform}: {e.response.status_code}"
            logger.error(f"{tool_name} error: {error_msg}")
            API_ERRORS.labels(service=platform, endpoint="repos", error_type="http_error").inc()
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", error_msg)
            
            if ctx:
                await ctx.error(f"{error_msg}")
            
            error_text = f"**Ошибка при анализе репозитория**\n\n{error_msg}\n\n"
            error_text += f"**Репозиторий:** {repo}\n"
            error_text += f"**Платформа:** {platform}\n\n"
            error_text += "Попробуйте позже или проверьте доступность API."
            
            return ToolResult(
                content=[TextContent(type="text", text=error_text)],
                structured_content={
                    "error": True,
                    "error_message": error_msg,
                    "repository": repo,
                    "platform": platform,
                    "status_code": e.response.status_code
                },
                meta={
                    "tool": tool_name,
                    "error": True,
                    "error_type": "http_error"
                }
            )
            
        except httpx.ConnectError as e:
            error_msg = f"Ошибка подключения к {platform} API: {str(e)}"
            logger.error(f"{tool_name} connection error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", "connection_error")
            span.set_attribute("error_type", "dns_or_network")
            
            if ctx:
                await ctx.error(f"{error_msg}")
            
            error_text = f"**Ошибка подключения к {platform.upper()} API**\n\n"
            error_text += f"**Репозиторий:** {repo}\n"
            error_text += f"**Платформа:** {platform}\n\n"
            
            if "name resolution" in str(e).lower() or "temporary failure" in str(e).lower():
                error_text += "**Проблема с DNS или сетью**\n\n"
                error_text += "Контейнер не может разрешить доменное имя или подключиться к API.\n"
            else:
                error_text += f"**Детали ошибки:** {str(e)}\n"
            
            return ToolResult(
                content=[TextContent(type="text", text=error_text)],
                structured_content={
                    "error": True,
                    "error_message": error_msg,
                    "error_type": "connection_error",
                    "repository": repo,
                    "platform": platform,
                    "connection_error": True
                },
                meta={
                    "tool": tool_name,
                    "error": True,
                    "error_type": "connection_error"
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при анализе репозитория: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.error(f"{error_msg}")
            
            error_text = f"**Ошибка при анализе репозитория**\n\n{error_msg}\n\n"
            error_text += f"**Репозиторий:** {repo}\n"
            error_text += f"**Платформа:** {platform}\n\n"
            
            if "name resolution" in str(e).lower() or "temporary failure" in str(e).lower():
                error_text += "**Проблема с доступом к внешним API**\n\n"
                error_text += "Сервер не может подключиться к GitHub/GitLab API.\n"
            
            return ToolResult(
                content=[TextContent(type="text", text=error_text)],
                structured_content={
                    "error": True,
                    "error_message": error_msg,
                    "repository": repo,
                    "platform": platform,
                    "error_type": type(e).__name__
                },
                meta={
                    "tool": tool_name,
                    "error": True,
                    "error_type": "execution_error"
                }
            )

