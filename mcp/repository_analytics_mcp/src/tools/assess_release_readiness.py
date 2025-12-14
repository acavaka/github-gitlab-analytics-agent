"""Инструмент для оценки готовности к релизу."""

import httpx
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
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
async def fetch_github_release_data(repo: str) -> Dict[str, Any]:
    """Получает данные для оценки готовности к релизу из GitHub API."""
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
                params={"state": "open", "per_page": 100, "labels": "bug,blocker,critical"},
            )
            critical_issues = issues_response.json() if issues_response.status_code == 200 else []
            
            prs_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/pulls",
                headers=headers,
                params={"state": "open", "per_page": 100},
            )
            open_prs = prs_response.json() if prs_response.status_code == 200 else []
            
            releases_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/releases",
                headers=headers,
                params={"per_page": 1},
            )
            latest_release = releases_response.json()[0] if releases_response.status_code == 200 and releases_response.json() else None
            
            workflows_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/actions/workflows",
                headers=headers,
            )
            workflows = workflows_response.json().get("workflows", []) if workflows_response.status_code == 200 else []
            
            runs_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/actions/runs",
                headers=headers,
                params={"per_page": 10, "branch": "main"},
            )
            recent_runs = runs_response.json().get("workflow_runs", []) if runs_response.status_code == 200 else []
            
            return {
                "repo": repo_data,
                "critical_issues": critical_issues,
                "open_prs": open_prs,
                "latest_release": latest_release,
                "workflows": workflows,
                "recent_runs": recent_runs,
            }
    
    return await retry_with_backoff(_fetch)


@cached
async def fetch_gitlab_release_data(repo: str) -> Dict[str, Any]:
    """Получает данные для оценки готовности к релизу из GitLab API."""
    async def _fetch():
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            project_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}",
                headers=headers,
            )
            project_response.raise_for_status()
            project_data = project_response.json()
            
            issues_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/issues",
                headers=headers,
                params={"state": "opened", "per_page": 100, "labels": "bug,blocker,critical"},
            )
            critical_issues = issues_response.json() if issues_response.status_code == 200 else []
            
            mrs_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/merge_requests",
                headers=headers,
                params={"state": "opened", "per_page": 100},
            )
            open_mrs = mrs_response.json() if mrs_response.status_code == 200 else []
            
            releases_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/releases",
                headers=headers,
                params={"per_page": 1},
            )
            latest_release = releases_response.json()[0] if releases_response.status_code == 200 and releases_response.json() else None
            
            pipelines_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/pipelines",
                headers=headers,
                params={"per_page": 10, "ref": "main"},
            )
            recent_pipelines = pipelines_response.json() if pipelines_response.status_code == 200 else []
            
            return {
                "repo": project_data,
                "critical_issues": critical_issues,
                "open_mrs": open_mrs,
                "latest_release": latest_release,
                "recent_pipelines": recent_pipelines,
            }
    
    return await retry_with_backoff(_fetch)


def assess_readiness(data: Dict[str, Any], platform: str) -> Dict[str, Any]:
    """Оценивает готовность к релизу на основе данных."""
    readiness_score = 100
    blockers = []
    warnings = []
    
    if platform == "github":
        critical_issues = data.get("critical_issues", [])
        open_prs = data.get("open_prs", [])
        latest_release = data.get("latest_release")
        recent_runs = data.get("recent_runs", [])
        
        if critical_issues:
            blockers.append({
                "type": "critical_issues",
                "message": f"Найдено {len(critical_issues)} критичных issues с метками bug/blocker/critical",
                "count": len(critical_issues),
            })
            readiness_score -= len(critical_issues) * 10
        
        blocking_prs = [pr for pr in open_prs if any(label.get("name") in ["blocker", "do-not-merge", "wip"] for label in pr.get("labels", []))]
        if blocking_prs:
            blockers.append({
                "type": "blocking_prs",
                "message": f"Найдено {len(blocking_prs)} PR с метками blocker/do-not-merge/wip",
                "count": len(blocking_prs),
            })
            readiness_score -= len(blocking_prs) * 5
        
        if recent_runs:
            failed_runs = [r for r in recent_runs if r.get("conclusion") == "failure"]
            if failed_runs:
                warnings.append({
                    "type": "failed_ci",
                    "message": f"Последние CI/CD пайплайны падают: {len(failed_runs)} из {len(recent_runs)}",
                    "count": len(failed_runs),
                })
                readiness_score -= len(failed_runs) * 5
        else:
            warnings.append({
                "type": "no_ci",
                "message": "Нет данных о CI/CD пайплайнах",
            })
            readiness_score -= 10
        
        if open_prs:
            large_prs = [pr for pr in open_prs if pr.get("additions", 0) + pr.get("deletions", 0) > 1000]
            if large_prs:
                warnings.append({
                    "type": "large_prs",
                    "message": f"Есть большие открытые PR: {len(large_prs)}",
                    "count": len(large_prs),
                })
                readiness_score -= len(large_prs) * 2
    else:
        critical_issues = data.get("critical_issues", [])
        open_mrs = data.get("open_mrs", [])
        latest_release = data.get("latest_release")
        recent_pipelines = data.get("recent_pipelines", [])
        
        if critical_issues:
            blockers.append({
                "type": "critical_issues",
                "message": f"Найдено {len(critical_issues)} критичных issues с метками bug/blocker/critical",
                "count": len(critical_issues),
            })
            readiness_score -= len(critical_issues) * 10
        
        blocking_mrs = [mr for mr in open_mrs if any(label in ["blocker", "do-not-merge", "wip"] for label in mr.get("labels", []))]
        if blocking_mrs:
            blockers.append({
                "type": "blocking_mrs",
                "message": f"Найдено {len(blocking_mrs)} MR с метками blocker/do-not-merge/wip",
                "count": len(blocking_mrs),
            })
            readiness_score -= len(blocking_mrs) * 5
        
        if recent_pipelines:
            failed_pipelines = [p for p in recent_pipelines if p.get("status") == "failed"]
            if failed_pipelines:
                warnings.append({
                    "type": "failed_ci",
                    "message": f"Последние CI/CD пайплайны падают: {len(failed_pipelines)} из {len(recent_pipelines)}",
                    "count": len(failed_pipelines),
                })
                readiness_score -= len(failed_pipelines) * 5
        else:
            warnings.append({
                "type": "no_ci",
                "message": "Нет данных о CI/CD пайплайнах",
            })
            readiness_score -= 10
    
    readiness_score = max(0, min(100, readiness_score))
    
    if readiness_score >= 80:
        readiness_level = "ready"
        readiness_message = "Проект готов к релизу"
    elif readiness_score >= 60:
        readiness_level = "almost_ready"
        readiness_message = "Проект почти готов, но есть предупреждения"
    else:
        readiness_level = "not_ready"
        readiness_message = "Проект не готов к релизу, есть блокеры"
    
    return {
        "readiness_score": readiness_score,
        "readiness_level": readiness_level,
        "readiness_message": readiness_message,
        "blockers": blockers,
        "warnings": warnings,
    }


@mcp.tool(
    name="assess_release_readiness",
    description="""Оценивает готовность проекта к релизу.
    
Инструмент проверяет:
- Критичные issues и блокеры
- Открытые PR/MR с метками blocker/do-not-merge
- Статус CI/CD пайплайнов
- Большие незамерженные изменения
- Последний релиз

Генерирует оценку готовности (0-100) и рекомендации по устранению блокеров.
"""
)
async def assess_release_readiness(
    repo: str = Field(
        ...,
        description="Репозиторий в формате owner/repo для GitHub или owner/repo/project_id для GitLab"
    ),
    platform: str = Field(
        ...,
        description="Платформа: 'github' или 'gitlab'"
    ),
    ctx: Context = None
) -> ToolResult:
    
    with TOOL_DURATION.labels(tool_name="assess_release_readiness").time():
        span = tracer.start_span("assess_release_readiness")
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        
        try:
            if ctx:
                await ctx.info(f"Оцениваю готовность к релизу для {repo} на {platform}...")
            
            if platform not in ["github", "gitlab"]:
                TOOL_CALLS.labels(tool_name="assess_release_readiness", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неподдерживаемая платформа"))
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if platform == "github":
                API_CALLS.labels(service="github", endpoint="repos", status="started").inc()
                data = await fetch_github_release_data(repo)
                API_CALLS.labels(service="github", endpoint="repos", status="success").inc()
            else:
                API_CALLS.labels(service="gitlab", endpoint="projects", status="started").inc()
                data = await fetch_gitlab_release_data(repo)
                API_CALLS.labels(service="gitlab", endpoint="projects", status="success").inc()
            
            if ctx:
                await ctx.report_progress(progress=50, total=100)
            
            assessment = assess_readiness(data, platform)
            
            recommendations = []
            if assessment["blockers"]:
                for blocker in assessment["blockers"]:
                    if blocker["type"] == "critical_issues":
                        recommendations.append(f"Устраните {blocker['count']} критичных issues перед релизом")
                    elif blocker["type"] in ["blocking_prs", "blocking_mrs"]:
                        recommendations.append(f"Закройте или удалите метки blocker/do-not-merge у {blocker['count']} PR/MR")
            
            if assessment["warnings"]:
                for warning in assessment["warnings"]:
                    if warning["type"] == "failed_ci":
                        recommendations.append("Исправьте падающие CI/CD пайплайны перед релизом")
                    elif warning["type"] == "no_ci":
                        recommendations.append("Настройте CI/CD для автоматической проверки перед релизом")
                    elif warning["type"] == "large_prs":
                        recommendations.append("Рассмотрите возможность мерджа или отката больших PR перед релизом")
            
            if not recommendations:
                recommendations.append("Проект готов к релизу! Все проверки пройдены.")
            
            result = {
                "repository": repo,
                "platform": platform,
                **assessment,
                "recommendations": recommendations,
                "latest_release": data.get("latest_release", {}).get("tag_name") if data.get("latest_release") else None,
            }
            
            formatted_text = format_analytics_result("Оценка готовности к релизу", result)
            
            TOOL_CALLS.labels(tool_name="assess_release_readiness", status="success").inc()
            span.set_status(trace.Status(trace.StatusCode.OK))
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": "assess_release_readiness",
                    "platform": platform,
                }
            )
            
        except httpx.HTTPStatusError as e:
            error_msg = f"Ошибка API {e.response.status_code}: {e.response.text[:200]}"
            logger.error(error_msg)
            API_ERRORS.labels(service=platform, endpoint="repos", error_type="http_error").inc()
            TOOL_CALLS.labels(tool_name="assess_release_readiness", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        except Exception as e:
            error_msg = f"Ошибка при оценке готовности к релизу: {str(e)}"
            logger.error(error_msg, exc_info=True)
            TOOL_CALLS.labels(tool_name="assess_release_readiness", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        finally:
            span.end()

