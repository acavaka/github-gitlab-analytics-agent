"""Инструмент для анализа узких мест в code review."""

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
async def fetch_github_prs_with_reviews(repo: str, period_days: int) -> List[Dict[str, Any]]:
    """Получает PR с информацией о ревью из GitHub API."""
    async def _fetch():
        headers = {}
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        headers["Accept"] = "application/vnd.github.v3+json"
        
        since_date = datetime.now() - timedelta(days=period_days)
        since_str = since_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        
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
                        "sort": "updated",
                        "direction": "desc",
                        "per_page": per_page,
                        "page": page,
                    },
                )
                response.raise_for_status()
                prs = response.json()
                
                if not prs:
                    break
                
                for pr in prs:
                    created_at = pr.get("created_at")
                    if created_at:
                        pr_date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                        if pr_date.replace(tzinfo=None) < since_date:
                            break
                    
                    pr_number = pr.get("number")
                    
                    reviews_response = await client.get(
                        f"{GITHUB_API_BASE_URL}/repos/{repo}/pulls/{pr_number}/reviews",
                        headers=headers,
                    )
                    reviews = reviews_response.json() if reviews_response.status_code == 200 else []
                    
                    review_comments_response = await client.get(
                        f"{GITHUB_API_BASE_URL}/repos/{repo}/pulls/{pr_number}/comments",
                        headers=headers,
                    )
                    review_comments = review_comments_response.json() if review_comments_response.status_code == 200 else []
                    
                    pr["reviews"] = reviews
                    pr["review_comments"] = review_comments
                    all_prs.append(pr)
                
                if len(prs) < per_page:
                    break
                
                page += 1
                if page > 10:
                    break
        
        return all_prs
    
    return await retry_with_backoff(_fetch)


@cached
async def fetch_gitlab_mrs_with_reviews(repo: str, period_days: int) -> List[Dict[str, Any]]:
    """Получает MR с информацией о ревью из GitLab API."""
    async def _fetch():
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        since_date = datetime.now() - timedelta(days=period_days)
        
        all_mrs = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITLAB_API_BASE_URL}/projects/{project_id}/merge_requests",
                    headers=headers,
                    params={
                        "state": "all",
                        "order_by": "updated_at",
                        "sort": "desc",
                        "per_page": per_page,
                        "page": page,
                    },
                )
                response.raise_for_status()
                mrs = response.json()
                
                if not mrs:
                    break
                
                for mr in mrs:
                    created_at = mr.get("created_at")
                    if created_at:
                        try:
                            mr_date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                            if mr_date.replace(tzinfo=None) < since_date:
                                break
                        except:
                            pass
                    
                    mr_iid = mr.get("iid")
                    
                    discussions_response = await client.get(
                        f"{GITLAB_API_BASE_URL}/projects/{project_id}/merge_requests/{mr_iid}/discussions",
                        headers=headers,
                    )
                    discussions = discussions_response.json() if discussions_response.status_code == 200 else []
                    
                    approvals_response = await client.get(
                        f"{GITLAB_API_BASE_URL}/projects/{project_id}/merge_requests/{mr_iid}/approvals",
                        headers=headers,
                    )
                    approvals = approvals_response.json() if approvals_response.status_code == 200 else {}
                    
                    mr["discussions"] = discussions
                    mr["approvals"] = approvals
                    all_mrs.append(mr)
                
                if len(mrs) < per_page:
                    break
                
                page += 1
                if page > 10:
                    break
        
        return all_mrs
    
    return await retry_with_backoff(_fetch)


def analyze_pr_review_time(pr: Dict[str, Any], platform: str) -> Dict[str, Any]:
    """Анализирует время ревью для одного PR/MR."""
    created_at = pr.get("created_at")
    merged_at = pr.get("merged_at")
    closed_at = pr.get("closed_at")
    updated_at = pr.get("updated_at")
    
    if not created_at:
        return {"review_time_hours": None, "status": "unknown"}
    
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00")) if updated_at else datetime.now()
        
        if platform == "github":
            reviews = pr.get("reviews", [])
            approved_reviews = [r for r in reviews if r.get("state") == "APPROVED"]
            changes_requested = [r for r in reviews if r.get("state") == "CHANGES_REQUESTED"]
            review_comments = pr.get("review_comments", [])
            
            first_review = None
            if reviews:
                first_review_date = min([r.get("submitted_at") for r in reviews if r.get("submitted_at")])
                if first_review_date:
                    first_review = datetime.fromisoformat(first_review_date.replace("Z", "+00:00"))
            
            time_to_first_review = (first_review - created).total_seconds() / 3600 if first_review else None
            total_review_time = (updated - created).total_seconds() / 3600
            
            return {
                "review_time_hours": total_review_time,
                "time_to_first_review_hours": time_to_first_review,
                "status": pr.get("state", "unknown"),
                "has_approvals": len(approved_reviews) > 0,
                "has_changes_requested": len(changes_requested) > 0,
                "review_comments_count": len(review_comments),
                "reviews_count": len(reviews),
            }
        else:
            discussions = pr.get("discussions", [])
            approvals = pr.get("approvals", {})
            approved_by = approvals.get("approved_by", [])
            
            first_comment = None
            if discussions:
                first_comment_dates = []
                for disc in discussions:
                    notes = disc.get("notes", [])
                    for note in notes:
                        created_at_note = note.get("created_at")
                        if created_at_note:
                            first_comment_dates.append(created_at_note)
                
                if first_comment_dates:
                    first_comment_date = min(first_comment_dates)
                    first_comment = datetime.fromisoformat(first_comment_date.replace("Z", "+00:00"))
            
            time_to_first_review = (first_comment - created).total_seconds() / 3600 if first_comment else None
            total_review_time = (updated - created).total_seconds() / 3600
            
            return {
                "review_time_hours": total_review_time,
                "time_to_first_review_hours": time_to_first_review,
                "status": pr.get("state", "unknown"),
                "has_approvals": len(approved_by) > 0,
                "review_comments_count": len(discussions),
            }
    except Exception as e:
        logger.warning(f"Ошибка при анализе PR: {e}")
        return {"review_time_hours": None, "status": "error"}


@mcp.tool(
    name="analyze_code_review_bottlenecks",
    description="""Анализирует узкие места в процессе code review.
    
Инструмент выявляет проблемы:
- Долгие PR без ревью (более 3 дней)
- Отсутствие ревьюеров
- Долгое время до первого ревью
- PR с запросами изменений, которые не исправляются
- Недостаточное количество ревьюеров

Генерирует рекомендации по оптимизации процесса code review.
"""
)
async def analyze_code_review_bottlenecks(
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
    
    with TOOL_DURATION.labels(tool_name="analyze_code_review_bottlenecks").time():
        span = tracer.start_span("analyze_code_review_bottlenecks")
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("period_days", period_days)
        
        try:
            if ctx:
                await ctx.info(f"Анализирую узкие места в code review для {repo} на {platform}...")
            
            if platform not in ["github", "gitlab"]:
                TOOL_CALLS.labels(tool_name="analyze_code_review_bottlenecks", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неподдерживаемая платформа"))
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if period_days < 1 or period_days > 365:
                TOOL_CALLS.labels(tool_name="analyze_code_review_bottlenecks", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неверный период"))
                raise ValueError(f"Период должен быть от 1 до 365 дней, получен: {period_days}")
            
            if platform == "github":
                API_CALLS.labels(service="github", endpoint="pulls", status="started").inc()
                prs_data = await fetch_github_prs_with_reviews(repo, period_days)
                API_CALLS.labels(service="github", endpoint="pulls", status="success").inc()
            else:
                API_CALLS.labels(service="gitlab", endpoint="merge_requests", status="started").inc()
                prs_data = await fetch_gitlab_mrs_with_reviews(repo, period_days)
                API_CALLS.labels(service="gitlab", endpoint="merge_requests", status="success").inc()
            
            if ctx:
                await ctx.report_progress(progress=50, total=100)
            
            bottlenecks = []
            prs_analysis = []
            
            for pr in prs_data:
                analysis = analyze_pr_review_time(pr, platform)
                prs_analysis.append({
                    "number": pr.get("number") or pr.get("iid"),
                    "title": pr.get("title", ""),
                    "state": pr.get("state", "unknown"),
                    **analysis
                })
                
                review_time = analysis.get("review_time_hours")
                if review_time:
                    if review_time > 72:
                        bottlenecks.append({
                            "type": "long_review_time",
                            "severity": "high",
                            "pr_number": pr.get("number") or pr.get("iid"),
                            "title": pr.get("title", ""),
                            "review_time_hours": review_time,
                            "message": f"PR #{pr.get('number') or pr.get('iid')} висит {review_time:.1f} часов без ревью"
                        })
                    
                    time_to_first = analysis.get("time_to_first_review_hours")
                    if time_to_first and time_to_first > 24:
                        bottlenecks.append({
                            "type": "slow_first_review",
                            "severity": "medium",
                            "pr_number": pr.get("number") or pr.get("iid"),
                            "title": pr.get("title", ""),
                            "time_to_first_review_hours": time_to_first,
                            "message": f"PR #{pr.get('number') or pr.get('iid')} ждал первого ревью {time_to_first:.1f} часов"
                        })
                    
                    if not analysis.get("has_approvals") and pr.get("state") == "open":
                        bottlenecks.append({
                            "type": "no_approvals",
                            "severity": "medium",
                            "pr_number": pr.get("number") or pr.get("iid"),
                            "title": pr.get("title", ""),
                            "message": f"PR #{pr.get('number') or pr.get('iid')} открыт без одобрений"
                        })
                    
                    if analysis.get("has_changes_requested") and pr.get("state") == "open":
                        bottlenecks.append({
                            "type": "unaddressed_changes",
                            "severity": "high",
                            "pr_number": pr.get("number") or pr.get("iid"),
                            "title": pr.get("title", ""),
                            "message": f"PR #{pr.get('number') or pr.get('iid')} имеет запросы изменений, которые не исправлены"
                        })
            
            avg_review_time = sum([p.get("review_time_hours", 0) or 0 for p in prs_analysis]) / len(prs_analysis) if prs_analysis else 0
            avg_time_to_first = sum([p.get("time_to_first_review_hours", 0) or 0 for p in prs_analysis if p.get("time_to_first_review_hours")]) / len([p for p in prs_analysis if p.get("time_to_first_review_hours")]) if prs_analysis else 0
            
            recommendations = []
            if avg_review_time > 72:
                recommendations.append("Среднее время ревью превышает 3 дня. Рассмотрите назначение dedicated code reviewers.")
            if avg_time_to_first > 24:
                recommendations.append("Время до первого ревью превышает 24 часа. Настройте автоматические уведомления для ревьюеров.")
            if len([b for b in bottlenecks if b["type"] == "no_approvals"]) > len(prs_analysis) * 0.3:
                recommendations.append("Более 30% PR не имеют одобрений. Убедитесь, что процесс ревью четко определен.")
            if len([b for b in bottlenecks if b["type"] == "unaddressed_changes"]) > 0:
                recommendations.append("Есть PR с неисправленными запросами изменений. Настройте напоминания для авторов PR.")
            
            if not recommendations:
                recommendations.append("Процесс code review работает эффективно. Продолжайте в том же духе!")
            
            result = {
                "repository": repo,
                "platform": platform,
                "period_days": period_days,
                "total_prs_analyzed": len(prs_analysis),
                "average_review_time_hours": round(avg_review_time, 2),
                "average_time_to_first_review_hours": round(avg_time_to_first, 2),
                "bottlenecks_count": len(bottlenecks),
                "bottlenecks": bottlenecks,
                "recommendations": recommendations,
                "prs_summary": prs_analysis[:10],
            }
            
            formatted_text = format_analytics_result("Анализ узких мест в code review", result)
            
            TOOL_CALLS.labels(tool_name="analyze_code_review_bottlenecks", status="success").inc()
            span.set_status(trace.Status(trace.StatusCode.OK))
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": "analyze_code_review_bottlenecks",
                    "platform": platform,
                    "period_days": period_days,
                }
            )
            
        except httpx.HTTPStatusError as e:
            error_msg = f"Ошибка API {e.response.status_code}: {e.response.text[:200]}"
            logger.error(error_msg)
            API_ERRORS.labels(service=platform, endpoint="pulls", error_type="http_error").inc()
            TOOL_CALLS.labels(tool_name="analyze_code_review_bottlenecks", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        except Exception as e:
            error_msg = f"Ошибка при анализе узких мест: {str(e)}"
            logger.error(error_msg, exc_info=True)
            TOOL_CALLS.labels(tool_name="analyze_code_review_bottlenecks", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        finally:
            span.end()

