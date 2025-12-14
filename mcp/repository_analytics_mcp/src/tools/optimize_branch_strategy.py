"""Инструмент для оптимизации стратегии веток."""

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
async def fetch_github_branches(repo: str) -> List[Dict[str, Any]]:
    """Получает список веток из GitHub API."""
    async def _fetch():
        headers = {}
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        headers["Accept"] = "application/vnd.github.v3+json"
        
        all_branches = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITHUB_API_BASE_URL}/repos/{repo}/branches",
                    headers=headers,
                    params={
                        "per_page": per_page,
                        "page": page,
                    },
                )
                response.raise_for_status()
                branches = response.json()
                
                if not branches:
                    break
                
                for branch in branches:
                    branch_name = branch.get("name")
                    
                    branch_detail_response = await client.get(
                        f"{GITHUB_API_BASE_URL}/repos/{repo}/branches/{branch_name}",
                        headers=headers,
                    )
                    if branch_detail_response.status_code == 200:
                        branch_detail = branch_detail_response.json()
                        branch["commit"] = branch_detail.get("commit", {})
                        branch["protected"] = branch_detail.get("protected", False)
                    
                    compare_response = await client.get(
                        f"{GITHUB_API_BASE_URL}/repos/{repo}/compare/main...{branch_name}",
                        headers=headers,
                    )
                    if compare_response.status_code == 200:
                        compare_data = compare_response.json()
                        branch["ahead_by"] = compare_data.get("ahead_by", 0)
                        branch["behind_by"] = compare_data.get("behind_by", 0)
                        branch["commits"] = compare_data.get("commits", [])
                    
                    all_branches.append(branch)
                
                if len(branches) < per_page:
                    break
                
                page += 1
                if page > 10:
                    break
        
        return all_branches
    
    return await retry_with_backoff(_fetch)


@cached
async def fetch_gitlab_branches(repo: str) -> List[Dict[str, Any]]:
    """Получает список веток из GitLab API."""
    async def _fetch():
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        
        all_branches = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITLAB_API_BASE_URL}/projects/{project_id}/repository/branches",
                    headers=headers,
                    params={
                        "per_page": per_page,
                        "page": page,
                    },
                )
                response.raise_for_status()
                branches = response.json()
                
                if not branches:
                    break
                
                for branch in branches:
                    branch_name = branch.get("name")
                    
                    compare_response = await client.get(
                        f"{GITLAB_API_BASE_URL}/projects/{project_id}/repository/compare",
                        headers=headers,
                        params={
                            "from": "main",
                            "to": branch_name,
                        },
                    )
                    if compare_response.status_code == 200:
                        compare_data = compare_response.json()
                        branch["commits"] = compare_data.get("commits", [])
                    
                    all_branches.append(branch)
                
                if len(branches) < per_page:
                    break
                
                page += 1
                if page > 10:
                    break
        
        return all_branches
    
    return await retry_with_backoff(_fetch)


def analyze_branch(branch: Dict[str, Any], platform: str, threshold_days: int) -> Dict[str, Any]:
    """Анализирует одну ветку."""
    branch_name = branch.get("name", "")
    
    if platform == "github":
        commit = branch.get("commit", {})
        commit_date = commit.get("commit", {}).get("author", {}).get("date")
        ahead_by = branch.get("ahead_by", 0)
        behind_by = branch.get("behind_by", 0)
        protected = branch.get("protected", False)
    else:
        commit = branch.get("commit", {})
        commit_date = commit.get("committed_date")
        ahead_by = len(branch.get("commits", []))
        behind_by = 0
        protected = branch.get("protected", False)
    
    is_stale = False
    days_since_update = None
    
    if commit_date:
        try:
            commit_datetime = datetime.fromisoformat(commit_date.replace("Z", "+00:00"))
            days_since_update = (datetime.now() - commit_datetime.replace(tzinfo=None)).days
            is_stale = days_since_update > threshold_days
        except:
            pass
    
    return {
        "name": branch_name,
        "is_stale": is_stale,
        "days_since_update": days_since_update,
        "ahead_by": ahead_by,
        "behind_by": behind_by,
        "protected": protected,
        "has_conflicts": behind_by > 10,
    }


@mcp.tool(
    name="optimize_branch_strategy",
    description="""Анализирует и оптимизирует стратегию управления ветками.
    
Инструмент выявляет проблемы:
- Мертвые ветки (не обновлялись долгое время)
- Ветки с конфликтами (отстают от main)
- Слишком много активных веток
- Отсутствие защиты основных веток

Генерирует рекомендации по оптимизации стратегии веток и cleanup.
"""
)
async def optimize_branch_strategy(
    repo: str = Field(
        ...,
        description="Репозиторий в формате owner/repo для GitHub или owner/repo/project_id для GitLab"
    ),
    platform: str = Field(
        ...,
        description="Платформа: 'github' или 'gitlab'"
    ),
    threshold_days: int = Field(
        30,
        description="Порог для 'мертвых' веток в днях (по умолчанию 30)"
    ),
    ctx: Context = None
) -> ToolResult:
    
    with TOOL_DURATION.labels(tool_name="optimize_branch_strategy").time():
        span = tracer.start_span("optimize_branch_strategy")
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("threshold_days", threshold_days)
        
        try:
            if ctx:
                await ctx.info(f"Анализирую стратегию веток для {repo} на {platform}...")
            
            if platform not in ["github", "gitlab"]:
                TOOL_CALLS.labels(tool_name="optimize_branch_strategy", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неподдерживаемая платформа"))
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if threshold_days < 1 or threshold_days > 365:
                TOOL_CALLS.labels(tool_name="optimize_branch_strategy", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неверный порог"))
                raise ValueError(f"Порог должен быть от 1 до 365 дней, получен: {threshold_days}")
            
            if platform == "github":
                API_CALLS.labels(service="github", endpoint="branches", status="started").inc()
                branches_data = await fetch_github_branches(repo)
                API_CALLS.labels(service="github", endpoint="branches", status="success").inc()
            else:
                API_CALLS.labels(service="gitlab", endpoint="branches", status="started").inc()
                branches_data = await fetch_gitlab_branches(repo)
                API_CALLS.labels(service="gitlab", endpoint="branches", status="success").inc()
            
            if ctx:
                await ctx.report_progress(progress=50, total=100)
            
            main_branches = ["main", "master", "develop", "dev"]
            branches_analysis = []
            
            for branch in branches_data:
                branch_name = branch.get("name", "")
                if branch_name not in main_branches:
                    analysis = analyze_branch(branch, platform, threshold_days)
                    branches_analysis.append(analysis)
            
            total_branches = len(branches_analysis)
            stale_branches = [b for b in branches_analysis if b.get("is_stale")]
            branches_with_conflicts = [b for b in branches_analysis if b.get("has_conflicts")]
            protected_branches = [b for b in branches_analysis if b.get("protected")]
            
            issues = []
            if len(stale_branches) > total_branches * 0.3:
                issues.append({
                    "type": "too_many_stale_branches",
                    "severity": "medium",
                    "message": f"Много мертвых веток: {len(stale_branches)} из {total_branches}",
                    "value": len(stale_branches),
                })
            
            if len(branches_with_conflicts) > 0:
                issues.append({
                    "type": "branches_with_conflicts",
                    "severity": "high",
                    "message": f"Ветки с конфликтами: {len(branches_with_conflicts)}",
                    "value": len(branches_with_conflicts),
                })
            
            if total_branches > 50:
                issues.append({
                    "type": "too_many_branches",
                    "severity": "low",
                    "message": f"Слишком много веток: {total_branches}",
                    "value": total_branches,
                })
            
            recommendations = []
            if stale_branches:
                stale_names = [b["name"] for b in stale_branches[:10]]
                recommendations.append(f"Найдено {len(stale_branches)} мертвых веток (не обновлялись более {threshold_days} дней). Рекомендуется удалить: {', '.join(stale_names[:5])}")
            
            if branches_with_conflicts:
                conflict_names = [b["name"] for b in branches_with_conflicts[:10]]
                recommendations.append(f"Найдено {len(branches_with_conflicts)} веток с конфликтами. Рекомендуется обновить или удалить: {', '.join(conflict_names[:5])}")
            
            if total_branches > 50:
                recommendations.append(f"Слишком много веток ({total_branches}). Рассмотрите автоматический cleanup старых веток после мерджа.")
            
            if len(protected_branches) == 0:
                recommendations.append("Рекомендуется защитить основные ветки (main, master) от прямого пуша и удаления.")
            
            if not recommendations:
                recommendations.append("Стратегия управления ветками оптимальна. Продолжайте в том же духе!")
            
            result = {
                "repository": repo,
                "platform": platform,
                "threshold_days": threshold_days,
                "total_branches": total_branches,
                "stale_branches_count": len(stale_branches),
                "branches_with_conflicts_count": len(branches_with_conflicts),
                "protected_branches_count": len(protected_branches),
                "stale_branches": [{"name": b["name"], "days_since_update": b["days_since_update"]} for b in stale_branches[:20]],
                "branches_with_conflicts": [{"name": b["name"], "behind_by": b["behind_by"]} for b in branches_with_conflicts[:20]],
                "issues": issues,
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result("Оптимизация стратегии веток", result)
            
            TOOL_CALLS.labels(tool_name="optimize_branch_strategy", status="success").inc()
            span.set_status(trace.Status(trace.StatusCode.OK))
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": "optimize_branch_strategy",
                    "platform": platform,
                    "threshold_days": threshold_days,
                }
            )
            
        except httpx.HTTPStatusError as e:
            error_msg = f"Ошибка API {e.response.status_code}: {e.response.text[:200]}"
            logger.error(error_msg)
            API_ERRORS.labels(service=platform, endpoint="branches", error_type="http_error").inc()
            TOOL_CALLS.labels(tool_name="optimize_branch_strategy", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        except Exception as e:
            error_msg = f"Ошибка при анализе веток: {str(e)}"
            logger.error(error_msg, exc_info=True)
            TOOL_CALLS.labels(tool_name="optimize_branch_strategy", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        finally:
            span.end()

