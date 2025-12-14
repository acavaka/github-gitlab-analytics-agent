"""Инструмент для анализа активности команды."""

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


async def fetch_commits_for_period(repo: str, platform: str, period_days: int) -> List[Dict[str, Any]]:
    """Получает коммиты за период."""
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
                return commits_response.json()
            return []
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
                return commits_response.json()
            return []


@mcp.tool(
    name="analyze_team_activity",
    description="""Анализирует активность команды по всем репозиториям.
    
Инструмент собирает данные о коммитах с обеих платформ, анализирует активность по дням недели,
определяет топ контрибьюторов и выявляет паттерны работы команды.
"""
)
async def analyze_team_activity(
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
    Анализирует активность команды по всем репозиториям.
    
    Args:
        team_name: Название команды
        repos: Список репозиториев с указанием платформы (может быть JSON строка или массив)
        period_days: Период анализа в днях
        ctx: Контекст для логирования
    
    Returns:
        ToolResult: Результат анализа активности команды
    """
    tool_name = "analyze_team_activity"
    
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
            await ctx.info(f"👥 Анализирую активность команды {team_name} за последние {period_days} дней...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if not repos:
                raise ValueError("Список репозиториев не может быть пустым")
            
            if len(repos) > MAX_REPOSITORIES:
                raise ValueError(f"Максимальное количество репозиториев: {MAX_REPOSITORIES}")
            
            if period_days < 1 or period_days > 365:
                raise ValueError(f"Период должен быть от 1 до 365 дней")
            
            if ctx:
                await ctx.report_progress(progress=10, total=100)
            
            all_commits = []
            contributors_stats = defaultdict(int)
            day_of_week_stats = defaultdict(int)
            
            for i, repo_info in enumerate(repos):
                platform = repo_info["platform"]
                repo = repo_info["repo"]
                
                if ctx:
                    await ctx.info(f"Анализирую {repo} ({platform})...")
                    await ctx.report_progress(progress=10 + (i * 70 // len(repos)), total=100)
                
                commits = await fetch_commits_for_period(repo, platform, period_days)
                all_commits.extend(commits)
                
                for commit in commits:
                    if platform == "github":
                        author = commit.get("commit", {}).get("author", {}).get("name", "unknown")
                    else:
                        author = commit.get("author_name", "unknown")
                    
                    contributors_stats[author] += 1
                    
                    if platform == "github":
                        date_str = commit.get("commit", {}).get("author", {}).get("date", "")
                    else:
                        date_str = commit.get("created_at", "")
                    
                    if date_str:
                        try:
                            commit_date = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                            day_name = commit_date.strftime("%A")
                            day_of_week_stats[day_name] += 1
                        except:
                            pass
            
            top_contributors = sorted(
                contributors_stats.items(),
                key=lambda x: x[1],
                reverse=True
            )[:10]
            
            most_active_day = max(day_of_week_stats.items(), key=lambda x: x[1])[0] if day_of_week_stats else None
            
            patterns = []
            if day_of_week_stats.get("Monday", 0) + day_of_week_stats.get("Tuesday", 0) > len(all_commits) * 0.6:
                patterns.append("Больше активности в будние дни")
            if day_of_week_stats.get("Saturday", 0) + day_of_week_stats.get("Sunday", 0) > len(all_commits) * 0.2:
                patterns.append("Активность в выходные дни")
            
            recommendations = []
            if len(all_commits) < 50:
                recommendations.append("Низкая активность команды, рекомендуется увеличить частоту коммитов")
            if len(contributors_stats) < 3:
                recommendations.append("Мало контрибьюторов, рекомендуется привлечь больше участников")
            if not recommendations:
                recommendations.append("Команда показывает хорошую активность")
            
            if ctx:
                await ctx.report_progress(progress=95, total=100)
            
            result = {
                "team": team_name,
                "period_days": period_days,
                "total_commits": len(all_commits),
                "total_contributors": len(contributors_stats),
                "top_contributors": [
                    {"author": author, "commits": count}
                    for author, count in top_contributors
                ],
                "activity_by_day": dict(day_of_week_stats),
                "most_active_day": most_active_day,
                "patterns": patterns,
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Анализ активности команды")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info(f"Анализ завершен. Всего коммитов: {len(all_commits)}")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            span.set_attribute("total_commits", len(all_commits))
            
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
            error_msg = f"Ошибка при анализе активности команды: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

