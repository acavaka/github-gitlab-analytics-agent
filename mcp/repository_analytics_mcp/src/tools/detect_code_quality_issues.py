"""Инструмент для выявления проблем качества кода."""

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
    API_TIMEOUT_SECONDS,
    logger,
)
from metrics import TOOL_CALLS, API_CALLS, API_ERRORS, TOOL_DURATION
from tools.analyze_repository_health import (
    fetch_github_repo_data,
    fetch_gitlab_repo_data,
)
from tools.retry import retry_with_backoff
from tools.cache import cached
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


@cached
async def fetch_github_prs_since(repo: str, since_date: datetime) -> List[Dict[str, Any]]:
    """Получает PR из GitHub за период с пагинацией."""
    async def _fetch():
        headers = {}
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        headers["Accept"] = "application/vnd.github.v3+json"
        
        all_prs = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITHUB_API_BASE_URL}/repos/{repo}/pulls",
                    headers=headers,
                    params={
                        "state": "all",
                        "sort": "created",
                        "direction": "desc",
                        "per_page": per_page,
                        "page": page,
                    },
                )
                response.raise_for_status()
                prs = response.json()
                
                if not prs:
                    break
                
                filtered_prs = []
                should_stop = False
                for pr in prs:
                    created_at = pr.get("created_at")
                    if created_at:
                        try:
                            pr_date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                            if pr_date >= since_date:
                                filtered_prs.append(pr)
                            else:
                                should_stop = True
                                break
                        except:
                            pass
                
                all_prs.extend(filtered_prs)
                
                if should_stop:
                    break
                
                if len(prs) < per_page:
                    break
                
                page += 1
                
                if page > 10:
                    break
        
        return all_prs
    
    return await retry_with_backoff(_fetch)


@cached
async def fetch_gitlab_mrs_since(repo: str, since_date: datetime) -> List[Dict[str, Any]]:
    """Получает MR из GitLab за период с пагинацией."""
    async def _fetch():
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        # GitLab использует project_id или путь owner/repo
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        
        all_mrs = []
        page = 1
        per_page = 100
        
        since_str = since_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITLAB_API_BASE_URL}/projects/{project_id}/merge_requests",
                    headers=headers,
                    params={
                        "state": "all",
                        "created_after": since_str,
                        "per_page": per_page,
                        "page": page,
                        "order_by": "created_at",
                        "sort": "desc",
                    },
                )
                response.raise_for_status()
                mrs = response.json()
                
                if not mrs:
                    break
                
                all_mrs.extend(mrs)
                
                if len(mrs) < per_page:
                    break
                
                page += 1
                
                if page > 10:
                    break
        
        return all_mrs
    
    return await retry_with_backoff(_fetch)


async def analyze_pr_quality(pr: Dict[str, Any], platform: str) -> Dict[str, Any]:
    """Анализирует качество PR/MR."""
    issues = []
    
    body = pr.get("body") or pr.get("description", "")
    if not body or len(body.strip()) < 50:
        issues.append({
            "type": "missing_description",
            "severity": "medium",
            "message": "PR/MR без подробного описания",
        })
    
    additions = pr.get("additions") or pr.get("stats", {}).get("additions", 0) if isinstance(pr.get("stats"), dict) else 0
    deletions = pr.get("deletions") or pr.get("stats", {}).get("deletions", 0) if isinstance(pr.get("stats"), dict) else 0
    
    if additions == 0 and deletions == 0:
        changes_count = pr.get("changes_count") or pr.get("stats", {}).get("total", 0) if isinstance(pr.get("stats"), dict) else 0
        if changes_count > 0:
            additions = changes_count // 2
            deletions = changes_count // 2
    
    total_changes = additions + deletions
    
    if total_changes > 1000:
        issues.append({
            "type": "large_pr",
            "severity": "high",
            "message": f"Слишком большой PR/MR ({total_changes} изменений). Рекомендуется разбить на несколько",
        })
    elif total_changes > 500:
        issues.append({
            "type": "large_pr",
            "severity": "medium",
            "message": f"Большой PR/MR ({total_changes} изменений)",
        })
    
    comments = pr.get("comments", 0) or pr.get("user_notes_count", 0)
    
    if comments == 0 and total_changes > 200:
        issues.append({
            "type": "no_review",
            "severity": "medium",
            "message": "Нет комментариев в большом PR/MR",
        })
    
    return {
        "pr_number": pr.get("number") or pr.get("iid"),
        "issues": issues,
        "total_changes": total_changes,
    }


@mcp.tool(
    name="detect_code_quality_issues",
    description="""Выявляет проблемы качества кода в репозиториях.
    
Инструмент анализирует PR/MR, выявляет проблемы (большие PR, отсутствие описаний,
недостаточный review) и генерирует рекомендации по улучшению качества кода.
"""
)
async def detect_code_quality_issues(
    repo: str = Field(
        ...,
        description="Репозиторий в формате owner/repo для GitHub или owner/repo/project_id для GitLab"
    ),
    platform: str = Field(
        ...,
        description="Платформа: 'github' или 'gitlab'"
    ),
    period_days: int = Field(
        30,
        description="Период анализа в днях (по умолчанию 30)"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Выявляет проблемы качества кода.
    
    Args:
        repo: Репозиторий в формате owner/repo
        platform: Платформа ('github' или 'gitlab')
        period_days: Период анализа в днях
        ctx: Контекст для логирования
        
    Returns:
        ToolResult: Результат выявления проблем качества с деталями и рекомендациями
    """
    tool_name = "detect_code_quality_issues"
    
    with tracer.start_as_current_span(tool_name) as span:
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("period_days", period_days)
        
        if ctx:
            await ctx.info(f"🔍 Выявляю проблемы качества кода в {repo}...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if platform not in ["github", "gitlab"]:
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if period_days < 1 or period_days > 365:
                raise ValueError(f"Период должен быть от 1 до 365 дней")
            
            if ctx:
                await ctx.report_progress(progress=10, total=100)
            
            since_date = datetime.now() - timedelta(days=period_days)
            
            with TOOL_DURATION.labels(tool_name=tool_name).time():
                if platform == "github":
                    API_CALLS.labels(service="github", endpoint="pulls", status="started").inc()
                    prs = await fetch_github_prs_since(repo, since_date)
                    API_CALLS.labels(service="github", endpoint="pulls", status="success").inc()
                    logger.info(f"Получено {len(prs)} PR из GitHub для {repo} за последние {period_days} дней")
                else:
                    API_CALLS.labels(service="gitlab", endpoint="merge_requests", status="started").inc()
                    prs = await fetch_gitlab_mrs_since(repo, since_date)
                    API_CALLS.labels(service="gitlab", endpoint="merge_requests", status="success").inc()
                    logger.info(f"Получено {len(prs)} MR из GitLab для {repo} за последние {period_days} дней")
            
            if ctx:
                await ctx.report_progress(progress=50, total=100)
            
            all_issues = []
            prs_analyzed = 0
            
            logger.info(f"Начинаю анализ {len(prs)} PR/MR для {repo}")
            
            for pr in prs:
                try:
                    pr_number = pr.get("number") or pr.get("iid")
                    pr_analysis = await analyze_pr_quality(pr, platform)
                    all_issues.extend(pr_analysis["issues"])
                    prs_analyzed += 1
                    
                    if pr_analysis["issues"]:
                        logger.debug(f"PR {pr_number}: найдено {len(pr_analysis['issues'])} проблем")
                except Exception as e:
                    logger.warning(f"Ошибка при анализе PR {pr.get('number') or pr.get('iid')}: {e}", exc_info=True)
                    continue
            
            logger.info(f"Проанализировано {prs_analyzed} PR/MR, найдено {len(all_issues)} проблем качества")
            
            issues_by_type = {}
            issues_by_severity = {"high": 0, "medium": 0, "low": 0}
            
            for issue in all_issues:
                issue_type = issue["type"]
                severity = issue["severity"]
                
                if issue_type not in issues_by_type:
                    issues_by_type[issue_type] = []
                issues_by_type[issue_type].append(issue)
                
                issues_by_severity[severity] = issues_by_severity.get(severity, 0) + 1
            
            recommendations = []
            
            if issues_by_type.get("large_pr"):
                recommendations.append("Внедрить политику максимального размера PR/MR (рекомендуется < 500 строк)")
                recommendations.append("Использовать feature flags для больших изменений")
            
            if issues_by_type.get("missing_description"):
                recommendations.append("Требовать подробное описание для всех PR/MR")
                recommendations.append("Использовать шаблоны для PR/MR")
            
            if issues_by_type.get("no_review"):
                recommendations.append("Внедрить обязательный code review для всех PR/MR")
                recommendations.append("Настроить автоматические проверки (CI/CD)")
            
            if not recommendations:
                recommendations.append("Качество кода в норме. Продолжайте поддерживать текущие практики")
            
            if ctx:
                await ctx.report_progress(progress=95, total=100)
            
            result = {
                "repository": repo,
                "platform": platform,
                "period_days": period_days,
                "prs_analyzed": prs_analyzed,
                "total_issues": len(all_issues),
                "issues_by_type": {
                    k: len(v) for k, v in issues_by_type.items()
                },
                "issues_by_severity": issues_by_severity,
                "detailed_issues": all_issues[:20],  # Ограничиваем для читаемости
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Выявление проблем качества кода")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info(f"Выявлено {len(all_issues)} проблем качества в {prs_analyzed} PR/MR")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            span.set_attribute("total_issues", len(all_issues))
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "platform": platform,
                    "period_days": period_days,
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при выявлении проблем качества кода: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

