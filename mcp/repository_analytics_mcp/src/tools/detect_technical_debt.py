"""Инструмент для выявления техдолга."""

import httpx
import json
from datetime import datetime, timedelta
from typing import Dict, Any, List, Union
from fastmcp import Context
from mcp.types import TextContent
from opentelemetry import trace
from pydantic import Field, field_validator

from mcp_instance import mcp
from config import (
    GITHUB_API_BASE_URL,
    GITLAB_API_BASE_URL,
    GITHUB_API_TOKEN,
    GITLAB_API_TOKEN,
    MAX_REPOSITORIES,
    API_TIMEOUT_SECONDS,
    logger,
)
from metrics import TOOL_CALLS, API_CALLS, API_ERRORS, TOOL_DURATION
from tools.analyze_repository_health import (
    fetch_github_repo_data,
    fetch_gitlab_repo_data,
)
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


@mcp.tool(
    name="detect_technical_debt",
    description="""Выявляет техдолг во всех репозиториях.
    
Инструмент определяет старые issues/PR/MR, оценивает критичность проблем
и генерирует план по устранению техдолга.
"""
)
async def detect_technical_debt(
    repos: Union[List[Dict[str, str]], str] = Field(
        ...,
        description="Список репозиториев с указанием платформы (может быть JSON строка или массив)"
    ),
    threshold_days: int = Field(
        30,
        description="Порог для 'старых' issues/PR в днях (по умолчанию 30)"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Выявляет техдолг во всех репозиториях.
    
    Args:
        repos: Список репозиториев с указанием платформы
        threshold_days: Порог для 'старых' issues/PR в днях
        ctx: Контекст для логирования
        
    Returns:
        ToolResult: Результат выявления техдолга с планом по устранению
    """
    tool_name = "detect_technical_debt"
    
    with tracer.start_as_current_span(tool_name) as span:
        if isinstance(repos, str):
            try:
                repos = json.loads(repos)
            except json.JSONDecodeError as e:
                raise ValueError(f"Неверный формат JSON для repos: {e}")
        
        span.set_attribute("repos_count", len(repos))
        span.set_attribute("threshold_days", threshold_days)
        
        if ctx:
            await ctx.info(f"🔍 Выявляю техдолг в {len(repos)} репозиториях...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if not repos:
                raise ValueError("Список репозиториев не может быть пустым")
            
            if not isinstance(repos, list):
                raise ValueError(f"repos должен быть списком, получен: {type(repos)}")
            
            if len(repos) > MAX_REPOSITORIES:
                raise ValueError(f"Максимальное количество репозиториев: {MAX_REPOSITORIES}")
            
            if threshold_days < 1 or threshold_days > 365:
                raise ValueError(f"Порог должен быть от 1 до 365 дней")
            
            if ctx:
                await ctx.report_progress(progress=10, total=100)
            
            threshold_date = datetime.now() - timedelta(days=threshold_days)
            all_debt = []
            
            for i, repo_info in enumerate(repos):
                platform = repo_info["platform"]
                repo = repo_info["repo"]
                
                if ctx:
                    await ctx.info(f"Анализирую {repo} ({platform})...")
                    await ctx.report_progress(progress=10 + (i * 70 // len(repos)), total=100)
                
                with TOOL_DURATION.labels(tool_name=tool_name).time():
                    if platform == "github":
                        API_CALLS.labels(service="github", endpoint="repos", status="started").inc()
                        data = await fetch_github_repo_data(repo)
                        API_CALLS.labels(service="github", endpoint="repos", status="success").inc()
                    else:
                        API_CALLS.labels(service="gitlab", endpoint="projects", status="started").inc()
                        data = await fetch_gitlab_repo_data(repo)
                        API_CALLS.labels(service="gitlab", endpoint="projects", status="success").inc()
                
                old_issues = []
                for issue in data.get("issues", []):
                    if issue.get("state") == "open":
                        created_at = issue.get("created_at") or issue.get("updated_at")
                        if created_at:
                            try:
                                issue_date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                                if issue_date < threshold_date:
                                    old_issues.append({
                                        "number": issue.get("number") or issue.get("iid"),
                                        "title": issue.get("title", ""),
                                        "created_at": created_at,
                                        "days_old": (datetime.now() - issue_date.replace(tzinfo=None)).days,
                                    })
                            except:
                                pass
                
                old_prs = []
                prs_key = "prs" if platform == "github" else "mrs"
                for pr in data.get(prs_key, []):
                    state = pr.get("state")
                    if state == "open" or (platform == "gitlab" and state == "opened"):
                        created_at = pr.get("created_at") or pr.get("updated_at")
                        if created_at:
                            try:
                                pr_date = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                                if pr_date < threshold_date:
                                    old_prs.append({
                                        "number": pr.get("number") or pr.get("iid"),
                                        "title": pr.get("title", ""),
                                        "created_at": created_at,
                                        "days_old": (datetime.now() - pr_date.replace(tzinfo=None)).days,
                                    })
                            except:
                                pass
                
                criticality = "low"
                if len(old_issues) > 10 or len(old_prs) > 5:
                    criticality = "high"
                elif len(old_issues) > 5 or len(old_prs) > 2:
                    criticality = "medium"
                
                all_debt.append({
                    "repo": repo,
                    "platform": platform,
                    "old_issues": old_issues,
                    "old_prs": old_prs,
                    "total_old_issues": len(old_issues),
                    "total_old_prs": len(old_prs),
                    "criticality": criticality,
                })
            
            if ctx:
                await ctx.report_progress(progress=90, total=100)
            
            action_plan = []
            total_old_issues = sum(d["total_old_issues"] for d in all_debt)
            total_old_prs = sum(d["total_old_prs"] for d in all_debt)
            
            if total_old_issues > 0:
                action_plan.append({
                    "action": "Закрыть старые issues",
                    "count": total_old_issues,
                    "priority": "high" if total_old_issues > 10 else "medium",
                })
            
            if total_old_prs > 0:
                action_plan.append({
                    "action": "Закрыть или обновить старые PR/MR",
                    "count": total_old_prs,
                    "priority": "high" if total_old_prs > 5 else "medium",
                })
            
            recommendations = []
            for debt in all_debt:
                if debt["criticality"] == "high":
                    recommendations.append(
                        f"Критический техдолг в {debt['repo']}: {debt['total_old_issues']} старых issues, {debt['total_old_prs']} старых PR/MR"
                    )
                elif debt["criticality"] == "medium":
                    recommendations.append(
                        f"Умеренный техдолг в {debt['repo']}: требуется внимание"
                    )
            
            if not recommendations:
                recommendations.append("Техдолг в пределах нормы")
            
            result = {
                "repositories": all_debt,
                "summary": {
                    "total_old_issues": total_old_issues,
                    "total_old_prs": total_old_prs,
                    "repositories_with_debt": len([d for d in all_debt if d["total_old_issues"] > 0 or d["total_old_prs"] > 0]),
                },
                "action_plan": action_plan,
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Выявление техдолга")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info(f"Выявлено {total_old_issues} старых issues и {total_old_prs} старых PR/MR")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            span.set_attribute("total_old_issues", total_old_issues)
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "threshold_days": threshold_days,
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при выявлении техдолга: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

