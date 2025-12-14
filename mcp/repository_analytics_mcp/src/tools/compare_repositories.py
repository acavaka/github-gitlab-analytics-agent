"""Инструмент для сравнения репозиториев."""

import httpx
import json
from datetime import datetime, timedelta
from typing import Dict, Any, List, Union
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
    calculate_health_score,
)
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


async def analyze_repo_data(data: Dict[str, Any], platform: str) -> Dict[str, Any]:
    """Анализирует данные репозитория и возвращает метрики."""
    repo_info = data["repo"]
    
    open_issues = len([i for i in data.get("issues", []) if i.get("state") == "open"])
    closed_issues = len([i for i in data.get("issues", []) if i.get("state") == "closed"])
    
    if platform == "github":
        open_prs = len([pr for pr in data.get("prs", []) if pr.get("state") == "open"])
        contributors_count = len(data.get("contributors", []))
        stars = repo_info.get("stargazers_count", 0)
        forks = repo_info.get("forks_count", 0)
    else:
        open_prs = len([mr for mr in data.get("mrs", []) if mr.get("state") == "opened"])
        contributors_count = len(data.get("members", []))
        stars = repo_info.get("star_count", 0)
        forks = repo_info.get("forks_count", 0)
    
    metrics = {
        "commits": repo_info.get("size", 0) // 100,  # Приблизительно
        "contributors": contributors_count,
        "open_issues": open_issues,
        "closed_issues": closed_issues,
        "open_prs": open_prs if platform == "github" else 0,
        "open_mrs": open_prs if platform == "gitlab" else 0,
        "stars": stars,
        "forks": forks,
    }
    
    problems = []
    if open_issues > 10:
        problems.append(f"Много открытых issues ({open_issues})")
    if open_prs > 5:
        problems.append(f"Много открытых PR/MR ({open_prs})")
    
    health_score = calculate_health_score(metrics, problems)
    
    return {
        "metrics": metrics,
        "health_score": health_score,
        "problems": problems,
    }


@mcp.tool(
    name="compare_repositories",
    description="""Сравнивает несколько репозиториев (внутри одной платформы или между платформами).
    
Инструмент анализирует метрики репозиториев, выявляет различия в активности, качестве, техдолге
и генерирует рекомендации по улучшению.
"""
)
async def compare_repositories(
    repos: Union[List[Dict[str, str]], str] = Field(
        ...,
        description="Список репозиториев с указанием платформы (может быть JSON строка или массив). Пример: [{'platform': 'github', 'repo': 'owner/repo'}, {'platform': 'gitlab', 'repo': 'owner/repo'}]"
    ),
    metrics: Union[List[str], str] = Field(
        default=[],
        description="Какие метрики сравнивать (опционально). Если не указано, сравниваются все метрики. Может быть JSON строка или массив."
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Сравнивает несколько репозиториев на разных платформах.
    
    Args:
        repos: Список репозиториев с указанием платформы (может быть JSON строка или массив)
        metrics: Какие метрики сравнивать (опционально, может быть JSON строка или массив)
        ctx: Контекст для логирования
    
    Returns:
        ToolResult: Результат сравнения с различиями, сходствами и рекомендациями
    """
    tool_name = "compare_repositories"
    
    with tracer.start_as_current_span(tool_name) as span:
        # Парсим repos если это строка JSON (для совместимости с Cloud.ru UI)
        if isinstance(repos, str):
            try:
                repos = json.loads(repos)
            except json.JSONDecodeError as e:
                raise ValueError(f"Неверный формат JSON для repos: {e}")
        
        # Парсим metrics если это строка JSON
        if isinstance(metrics, str):
            try:
                metrics = json.loads(metrics)
            except json.JSONDecodeError as e:
                raise ValueError(f"Неверный формат JSON для metrics: {e}")
        
        if not isinstance(repos, list):
            raise ValueError(f"repos должен быть списком, получен: {type(repos)}")
        if not isinstance(metrics, list):
            raise ValueError(f"metrics должен быть списком, получен: {type(metrics)}")
        
        span.set_attribute("repos_count", len(repos))
        
        if ctx:
            await ctx.info(f"🔍 Сравниваю {len(repos)} репозиториев...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if not repos:
                raise ValueError("Список репозиториев не может быть пустым")
            
            if len(repos) > MAX_REPOSITORIES:
                raise ValueError(f"Максимальное количество репозиториев: {MAX_REPOSITORIES}, получено: {len(repos)}")
            
            for repo in repos:
                if "platform" not in repo or "repo" not in repo:
                    raise ValueError("Каждый репозиторий должен содержать 'platform' и 'repo'")
                if repo["platform"] not in ["github", "gitlab"]:
                    raise ValueError(f"Неподдерживаемая платформа: {repo['platform']}")
            
            if ctx:
                await ctx.report_progress(progress=10, total=100)
            
            repos_data = []
            for i, repo_info in enumerate(repos):
                platform = repo_info["platform"]
                repo = repo_info["repo"]
                
                if ctx:
                    await ctx.info(f"Получаю данные для {repo} ({platform})...")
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
                
                analysis = await analyze_repo_data(data, platform)
                repos_data.append({
                    "repo": repo,
                    "platform": platform,
                    **analysis,
                })
            
            if ctx:
                await ctx.report_progress(progress=80, total=100)
            
            differences = []
            similarities = []
            
            if len(repos_data) >= 2:
                repo1 = repos_data[0]
                repo2 = repos_data[1]
                
                if repo1["metrics"]["commits"] > repo2["metrics"]["commits"]:
                    differences.append(
                        f"{repo1['repo']} более активен ({repo1['metrics']['commits']} vs {repo2['metrics']['commits']} коммитов)"
                    )
                elif repo2["metrics"]["commits"] > repo1["metrics"]["commits"]:
                    differences.append(
                        f"{repo2['repo']} более активен ({repo2['metrics']['commits']} vs {repo1['metrics']['commits']} коммитов)"
                    )
                else:
                    similarities.append("Оба репозитория имеют схожую активность")
                
                if repo1["metrics"]["contributors"] != repo2["metrics"]["contributors"]:
                    differences.append(
                        f"Разное количество контрибьюторов: {repo1['repo']} ({repo1['metrics']['contributors']}) vs {repo2['repo']} ({repo2['metrics']['contributors']})"
                    )
                
                if repo1["metrics"]["open_issues"] > repo2["metrics"]["open_issues"]:
                    differences.append(
                        f"{repo1['repo']} имеет больше техдолга ({repo1['metrics']['open_issues']} vs {repo2['metrics']['open_issues']} issues)"
                    )
                elif repo2["metrics"]["open_issues"] > repo1["metrics"]["open_issues"]:
                    differences.append(
                        f"{repo2['repo']} имеет больше техдолга ({repo2['metrics']['open_issues']} vs {repo1['metrics']['open_issues']} issues)"
                    )
                
                if abs(repo1["health_score"] - repo2["health_score"]) > 1.0:
                    differences.append(
                        f"Разное здоровье проектов: {repo1['repo']} ({repo1['health_score']}/10) vs {repo2['repo']} ({repo2['health_score']}/10)"
                    )
            
            recommendations = []
            for repo_data in repos_data:
                if repo_data["health_score"] < 7.0:
                    recommendations.append(
                        f"Увеличить внимание к проекту {repo_data['repo']} (здоровье: {repo_data['health_score']}/10)"
                    )
                if repo_data["metrics"]["open_issues"] > 10:
                    recommendations.append(
                        f"Закрыть старые issues в {repo_data['repo']}"
                    )
            
            if not recommendations:
                recommendations.append("Оба репозитория в хорошем состоянии")
            
            if ctx:
                await ctx.report_progress(progress=95, total=100)
            
            result = {
                "repositories": repos_data,
                "comparison": {
                    "differences": differences,
                    "similarities": similarities,
                },
                "recommendations": recommendations,
            }
            
            formatted_text = format_analytics_result(result, "Сравнение репозиториев")
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info("Сравнение завершено")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "repos_count": len(repos),
                }
            )
            
        except httpx.HTTPStatusError as e:
            error_msg = f"Ошибка API: {e.response.status_code}"
            logger.error(f"{tool_name} error: {error_msg}")
            API_ERRORS.labels(service="unknown", endpoint="repos", error_type="http_error").inc()
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", error_msg)
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise ValueError(error_msg)
            
        except Exception as e:
            error_msg = f"Ошибка при сравнении репозиториев: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

