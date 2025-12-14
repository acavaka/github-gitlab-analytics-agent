"""Инструмент для расчета скорости команды."""

import httpx
import json
from datetime import datetime, timedelta
from typing import Dict, Any, List, Union
from collections import defaultdict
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
from tools.analyze_team_activity import fetch_commits_for_period
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


@mcp.tool(
    name="calculate_team_velocity",
    description="""Рассчитывает скорость команды (velocity) на основе коммитов и активности.
    
Инструмент анализирует коммиты за несколько периодов, вычисляет среднюю скорость,
выявляет тренды (ускорение/замедление) и прогнозирует будущую скорость.
"""
)
async def calculate_team_velocity(
    team_name: str = Field(
        ...,
        description="Название команды"
    ),
    repos: Union[List[Dict[str, str]], str] = Field(
        ...,
        description="Список репозиториев с указанием платформы (может быть JSON строка или массив)"
    ),
    period_days: int = Field(
        30,
        description="Период анализа в днях (по умолчанию 30)"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Рассчитывает скорость команды.
    
    Args:
        team_name: Название команды
        repos: Список репозиториев с указанием платформы (может быть JSON строка или массив)
        period_days: Период анализа в днях
        ctx: Контекст для логирования
    
    Returns:
        ToolResult: Результат расчета скорости с метриками, трендами и прогнозом
    """
    tool_name = "calculate_team_velocity"
    
    with tracer.start_as_current_span(tool_name) as span:
        # Парсим repos если это строка JSON (для совместимости с Cloud.ru UI)
        if isinstance(repos, str):
            try:
                repos = json.loads(repos)
            except json.JSONDecodeError as e:
                raise ValueError(f"Неверный формат JSON для repos: {e}")
        
        if not isinstance(repos, list):
            raise ValueError(f"repos должен быть списком, получен: {type(repos)}")
        
        span.set_attribute("team_name", team_name)
        span.set_attribute("repos_count", len(repos))
        span.set_attribute("period_days", period_days)
        
        if ctx:
            await ctx.info(f"Рассчитываю скорость команды {team_name}...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if not repos:
                raise ValueError("Список репозиториев не может быть пустым")
            
            if period_days < 1 or period_days > 365:
                raise ValueError(f"Период должен быть от 1 до 365 дней")
            
            if ctx:
                await ctx.report_progress(progress=10, total=100)
            
            periods = [
                (period_days, period_days // 2),  # Последние N дней
                (period_days // 2, 0),  # Предыдущие N/2 дней
            ]
            
            velocity_by_period = []
            
            for period_end, period_start in periods:
                period_commits = []
                
                for repo_info in repos:
                    platform = repo_info["platform"]
                    repo = repo_info["repo"]
                    
                    since = (datetime.now() - timedelta(days=period_end)).isoformat()
                    until = (datetime.now() - timedelta(days=period_start)).isoformat() if period_start > 0 else None
                    
                    commits = await fetch_commits_for_period(repo, platform, period_end)
                    
                    if until:
                        until_date = datetime.fromisoformat(until.replace("Z", "+00:00"))
                        filtered_commits = []
                        for commit in commits:
                            if platform == "github":
                                date_str = commit.get("commit", {}).get("author", {}).get("date", "")
                            else:
                                date_str = commit.get("created_at", "")
                            
                            if date_str:
                                try:
                                    commit_date = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                                    if commit_date <= until_date:
                                        filtered_commits.append(commit)
                                except:
                                    pass
                        commits = filtered_commits
                    
                    period_commits.extend(commits)
                
                period_length = period_end - period_start if period_start > 0 else period_end
                velocity = len(period_commits) / period_length if period_length > 0 else 0
                velocity_by_period.append({
                    "period": f"{period_start}-{period_end} дней назад",
                    "commits": len(period_commits),
                    "velocity": round(velocity, 2),
                })
            
            if ctx:
                await ctx.report_progress(progress=70, total=100)
            
            avg_velocity = sum(v["velocity"] for v in velocity_by_period) / len(velocity_by_period) if velocity_by_period else 0
            
            if len(velocity_by_period) >= 2:
                recent_velocity = velocity_by_period[0]["velocity"]
                previous_velocity = velocity_by_period[1]["velocity"]
                
                if recent_velocity > previous_velocity * 1.1:
                    trend = "accelerating"
                    trend_description = "Ускорение"
                elif recent_velocity < previous_velocity * 0.9:
                    trend = "slowing"
                    trend_description = "Замедление"
                else:
                    trend = "stable"
                    trend_description = "Стабильная"
            else:
                trend = "stable"
                trend_description = "Стабильная"
            
            if trend == "accelerating":
                forecast_velocity = avg_velocity * 1.1
            elif trend == "slowing":
                forecast_velocity = avg_velocity * 0.9
            else:
                forecast_velocity = avg_velocity
            
            recommendations = []
            if trend == "slowing":
                recommendations.append("Скорость команды снижается. Рекомендуется провести ретроспективу")
                recommendations.append("Проверить загрузку команды и наличие блокеров")
            elif trend == "accelerating":
                recommendations.append("Отличная динамика! Поддерживать текущий темп")
            else:
                recommendations.append("Стабильная скорость. Рассмотреть оптимизацию процессов")
            
            if avg_velocity < 1.0:
                recommendations.append("Низкая скорость. Рекомендуется увеличить частоту коммитов")
            
            if ctx:
                await ctx.report_progress(progress=95, total=100)
            
            result = {
                "team": team_name,
                "period_days": period_days,
                "average_velocity": round(avg_velocity, 2),
                "velocity_by_period": velocity_by_period,
                "trend": trend,
                "trend_description": trend_description,
                "forecast_velocity": round(forecast_velocity, 2),
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Расчет скорости команды")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info(f"Скорость команды: {avg_velocity:.2f} коммитов/день. Тренд: {trend_description}")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            span.set_attribute("avg_velocity", avg_velocity)
            span.set_attribute("trend", trend)
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "team_name": team_name,
                    "period_days": period_days,
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при расчете скорости команды: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

