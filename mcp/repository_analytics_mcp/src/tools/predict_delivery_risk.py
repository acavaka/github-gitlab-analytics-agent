"""Инструмент для оценки рисков срыва дедлайна."""

import httpx
from datetime import datetime, timedelta
from typing import Dict, Any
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
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


async def calculate_velocity(repo: str, platform: str, period_days: int) -> float:
    """Рассчитывает текущую скорость разработки (коммитов в день)."""
    since = (datetime.now() - timedelta(days=period_days)).isoformat()
    
    headers = {}
    if platform == "github":
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        headers["Accept"] = "application/vnd.github.v3+json"
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            commits_response = await client.get(
                f"{GITHUB_API_BASE_URL}/repos/{repo}/commits",
                headers=headers,
                params={"since": since, "per_page": 100},
            )
            if commits_response.status_code == 200:
                commits = commits_response.json()
                return len(commits) / period_days if period_days > 0 else 0
    else:
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            commits_response = await client.get(
                f"{GITLAB_API_BASE_URL}/projects/{project_id}/repository/commits",
                headers=headers,
                params={"since": since, "per_page": 100},
            )
            if commits_response.status_code == 200:
                commits = commits_response.json()
                return len(commits) / period_days if period_days > 0 else 0
    
    return 0.0


def calculate_risk_score(
    current_velocity: float,
    required_velocity: float,
    days_until_deadline: int
) -> Dict[str, Any]:
    """Рассчитывает оценку риска срыва дедлайна."""
    if required_velocity <= 0:
        return {
            "risk_score": 0.0,
            "risk_level": "low",
            "probability_on_time": 1.0,
        }
    
    velocity_ratio = current_velocity / required_velocity if required_velocity > 0 else 1.0
    
    if velocity_ratio >= 1.2:
        risk_score = 0.2
        risk_level = "low"
        probability = 0.9
    elif velocity_ratio >= 1.0:
        risk_score = 0.4
        risk_level = "low"
        probability = 0.75
    elif velocity_ratio >= 0.8:
        risk_score = 0.6
        risk_level = "medium"
        probability = 0.5
    elif velocity_ratio >= 0.6:
        risk_score = 0.75
        risk_level = "high"
        probability = 0.3
    else:
        risk_score = 0.9
        risk_level = "critical"
        probability = 0.1
    
    if days_until_deadline < 7:
        risk_score = min(1.0, risk_score + 0.2)
        probability = max(0.0, probability - 0.2)
    elif days_until_deadline < 14:
        risk_score = min(1.0, risk_score + 0.1)
        probability = max(0.0, probability - 0.1)
    
    return {
        "risk_score": round(risk_score, 2),
        "risk_level": risk_level,
        "probability_on_time": round(probability, 2),
    }


@mcp.tool(
    name="predict_delivery_risk",
    description="""Оценивает риск срыва дедлайна на основе текущей скорости разработки.
    
Инструмент анализирует текущую скорость разработки, прогнозирует вероятность
срыва дедлайна и предлагает меры по снижению рисков.
"""
)
async def predict_delivery_risk(
    repo: str = Field(
        ...,
        description="Репозиторий в формате owner/repo для GitHub или owner/repo/project_id для GitLab"
    ),
    platform: str = Field(
        ...,
        description="Платформа: 'github' или 'gitlab'"
    ),
    deadline: str = Field(
        ...,
        description="Дата дедлайна в формате ISO 8601 (например, 2024-12-31)"
    ),
    target_commits: int = Field(
        None,
        description="Целевое количество коммитов до дедлайна (опционально)"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Оценивает риск срыва дедлайна.
    
    Args:
        repo: Репозиторий в формате owner/repo
        platform: Платформа ('github' или 'gitlab')
        deadline: Дата дедлайна в формате ISO 8601
        target_commits: Целевое количество коммитов (опционально)
        ctx: Контекст для логирования
        
    Returns:
        ToolResult: Результат оценки риска с вероятностью, уровнем риска и рекомендациями
    """
    tool_name = "predict_delivery_risk"
    
    with tracer.start_as_current_span(tool_name) as span:
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("deadline", deadline)
        
        if ctx:
            await ctx.info(f"Оцениваю риск срыва дедлайна для {repo}...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if platform not in ["github", "gitlab"]:
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            try:
                deadline_date = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
            except:
                raise ValueError(f"Неверный формат даты дедлайна: {deadline}. Используйте ISO 8601")
            
            days_until_deadline = (deadline_date - datetime.now(deadline_date.tzinfo)).days
            
            if days_until_deadline < 0:
                raise ValueError("Дедлайн уже прошел")
            
            if ctx:
                await ctx.report_progress(progress=20, total=100)
            
            current_velocity = await calculate_velocity(repo, platform, 30)
            
            if ctx:
                await ctx.report_progress(progress=60, total=100)
            

            if target_commits:
                required_velocity = target_commits / days_until_deadline if days_until_deadline > 0 else 0
            else:
                required_velocity = current_velocity * 1.2
            
            risk_assessment = calculate_risk_score(
                current_velocity,
                required_velocity,
                days_until_deadline
            )
            
            recommendations = []
            if risk_assessment["risk_level"] == "critical":
                recommendations.append("Критический риск! Немедленно увеличить команду на 2-3 разработчика")
                recommendations.append("Приоритизировать критичные задачи")
                recommendations.append("Упростить scope проекта")
                recommendations.append("Рассмотреть перенос дедлайна")
            elif risk_assessment["risk_level"] == "high":
                recommendations.append("Увеличить команду на 1-2 разработчика")
                recommendations.append("Приоритизировать критичные задачи")
                recommendations.append("Упростить scope проекта")
            elif risk_assessment["risk_level"] == "medium":
                recommendations.append("Увеличить частоту коммитов")
                recommendations.append("Оптимизировать процессы разработки")
            else:
                recommendations.append("Проект в хорошем состоянии, продолжайте в том же духе")
            
            if ctx:
                await ctx.report_progress(progress=90, total=100)
            
            result = {
                "repository": repo,
                "platform": platform,
                "deadline": deadline,
                "days_until_deadline": days_until_deadline,
                "current_velocity": round(current_velocity, 2),
                "required_velocity": round(required_velocity, 2),
                **risk_assessment,
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Оценка рисков дедлайна")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info(f"Оценка завершена. Уровень риска: {risk_assessment['risk_level']}")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            span.set_attribute("risk_level", risk_assessment["risk_level"])
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "platform": platform,
                    "deadline": deadline,
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при оценке рисков дедлайна: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

