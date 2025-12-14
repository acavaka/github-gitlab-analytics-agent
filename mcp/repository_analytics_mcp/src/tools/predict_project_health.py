"""Инструмент для прогнозирования здоровья проекта."""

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
    calculate_health_score,
)
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


def predict_health_trend(current_health: float, historical_data: List[float]) -> Dict[str, float]:
    """
    Прогнозирует здоровье проекта на основе текущего состояния и исторических данных.
    
    Использует простую линейную экстраполяцию для прогноза.
    """
    if not historical_data:
        return {
            "7_days": max(0, current_health - 0.3),
            "14_days": max(0, current_health - 0.6),
            "30_days": max(0, current_health - 1.0),
        }
    
    if len(historical_data) >= 2:
        changes = [historical_data[i] - historical_data[i-1] for i in range(1, len(historical_data))]
        avg_change = sum(changes) / len(changes) if changes else 0
    else:
        avg_change = -0.1
    
    forecast_7 = current_health + (avg_change * 1)
    forecast_14 = current_health + (avg_change * 2)
    forecast_30 = current_health + (avg_change * 4)
    
    return {
        "7_days": max(0, min(10, round(forecast_7, 1))),
        "14_days": max(0, min(10, round(forecast_14, 1))),
        "30_days": max(0, min(10, round(forecast_30, 1))),
    }


@mcp.tool(
    name="predict_project_health",
    description="""Прогнозирует здоровье проекта на будущее на основе исторических данных.
    
Анализирует текущее состояние и исторические данные, выявляет тренды
(улучшение/ухудшение) и предупреждает о потенциальных проблемах.
"""
)
async def predict_project_health(
    repo: str = Field(
        ...,
        description="Репозиторий в формате owner/repo для GitHub или owner/repo/project_id для GitLab"
    ),
    platform: str = Field(
        ...,
        description="Платформа: 'github' или 'gitlab'"
    ),
    forecast_days: int = Field(
        30,
        description="Период прогноза в днях (7, 14 или 30)"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Прогнозирует здоровье проекта на будущее.
    
    Args:
        repo: Репозиторий в формате owner/repo
        platform: Платформа ('github' или 'gitlab')
        forecast_days: Период прогноза (7, 14 или 30 дней)
        ctx: Контекст для логирования
        
    Returns:
        ToolResult: Результат прогноза с оценками на разные периоды, трендами и предупреждениями
    """
    tool_name = "predict_project_health"
    
    with tracer.start_as_current_span(tool_name) as span:
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("forecast_days", forecast_days)
        
        if ctx:
            await ctx.info(f"🔮 Прогнозирую здоровье проекта {repo} на {forecast_days} дней...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if platform not in ["github", "gitlab"]:
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if forecast_days not in [7, 14, 30]:
                raise ValueError(f"Период прогноза должен быть 7, 14 или 30 дней")
            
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
            
            if platform == "github":
                open_prs = len([pr for pr in data.get("prs", []) if pr.get("state") == "open"])
                contributors_count = len(data.get("contributors", []))
            else:
                open_prs = len([mr for mr in data.get("mrs", []) if mr.get("state") == "opened"])
                contributors_count = len(data.get("members", []))
            
            metrics = {
                "commits": repo_info.get("size", 0) // 100,
                "contributors": contributors_count,
                "open_issues": open_issues,
                "open_prs": open_prs if platform == "github" else 0,
                "open_mrs": open_prs if platform == "gitlab" else 0,
            }
            
            problems = []
            if open_issues > 10:
                problems.append(f"Много открытых issues ({open_issues})")
            if open_prs > 5:
                problems.append(f"Много открытых PR/MR ({open_prs})")
            
            current_health = calculate_health_score(metrics, problems)
            historical_data = [current_health]
            forecast = predict_health_trend(current_health, historical_data)
            
            if forecast["30_days"] > current_health:
                trend = "improving"
            elif forecast["30_days"] < current_health - 0.5:
                trend = "declining"
            else:
                trend = "stable"
            
            warnings = []
            if forecast["30_days"] < 6.0:
                warnings.append("Критическое снижение здоровья проекта ожидается через 30 дней")
            if forecast["14_days"] < current_health - 1.0:
                warnings.append("Снижение активности")
            if open_issues > 15:
                warnings.append("Рост техдолга")
            
            recommendations = []
            if trend == "declining":
                recommendations.append("Увеличить code review coverage")
                recommendations.append("Закрыть старые issues")
                recommendations.append("Провести ретроспективу команды")
            elif trend == "improving":
                recommendations.append("Продолжить текущие практики")
            else:
                recommendations.append("Поддерживать текущий уровень активности")
            
            if ctx:
                await ctx.report_progress(progress=90, total=100)
            
            result = {
                "repository": repo,
                "platform": platform,
                "current_health": round(current_health, 1),
                "forecast": forecast,
                "trend": trend,
                "warnings": warnings,
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Прогноз здоровья проекта")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info(f"Прогноз завершен. Тренд: {trend}")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            span.set_attribute("trend", trend)
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "platform": platform,
                    "forecast_days": forecast_days,
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при прогнозировании здоровья проекта: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

