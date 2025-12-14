"""Инструмент для анализа здоровья CI/CD пайплайнов."""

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
async def fetch_github_workflow_runs(repo: str, period_days: int) -> List[Dict[str, Any]]:
    """Получает информацию о workflow runs из GitHub Actions API."""
    async def _fetch():
        headers = {}
        if GITHUB_API_TOKEN:
            headers["Authorization"] = f"token {GITHUB_API_TOKEN}"
        headers["Accept"] = "application/vnd.github.v3+json"
        
        since_date = datetime.now() - timedelta(days=period_days)
        since_str = since_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        
        all_runs = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITHUB_API_BASE_URL}/repos/{repo}/actions/runs",
                    headers=headers,
                    params={
                        "per_page": per_page,
                        "page": page,
                        "created": f">{since_str}",
                    },
                )
                response.raise_for_status()
                data = response.json()
                runs = data.get("workflow_runs", [])
                
                if not runs:
                    break
                
                for run in runs:
                    run_id = run.get("id")
                    
                    jobs_response = await client.get(
                        f"{GITHUB_API_BASE_URL}/repos/{repo}/actions/runs/{run_id}/jobs",
                        headers=headers,
                    )
                    jobs = jobs_response.json().get("jobs", []) if jobs_response.status_code == 200 else []
                    
                    run["jobs"] = jobs
                    all_runs.append(run)
                
                if len(runs) < per_page:
                    break
                
                page += 1
                if page > 20:
                    break
        
        return all_runs
    
    return await retry_with_backoff(_fetch)


@cached
async def fetch_gitlab_pipelines(repo: str, period_days: int) -> List[Dict[str, Any]]:
    """Получает информацию о пайплайнах из GitLab CI/CD API."""
    async def _fetch():
        headers = {}
        if GITLAB_API_TOKEN:
            headers["Authorization"] = f"Bearer {GITLAB_API_TOKEN}"
        
        project_id = repo if repo.isdigit() else repo.replace("/", "%2F")
        since_date = datetime.now() - timedelta(days=period_days)
        since_str = since_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        
        all_pipelines = []
        page = 1
        per_page = 100
        
        async with httpx.AsyncClient(timeout=API_TIMEOUT_SECONDS) as client:
            while True:
                response = await client.get(
                    f"{GITLAB_API_BASE_URL}/projects/{project_id}/pipelines",
                    headers=headers,
                    params={
                        "per_page": per_page,
                        "page": page,
                        "updated_after": since_str,
                    },
                )
                response.raise_for_status()
                pipelines = response.json()
                
                if not pipelines:
                    break
                
                for pipeline in pipelines:
                    pipeline_id = pipeline.get("id")
                    
                    jobs_response = await client.get(
                        f"{GITLAB_API_BASE_URL}/projects/{project_id}/pipelines/{pipeline_id}/jobs",
                        headers=headers,
                    )
                    jobs = jobs_response.json() if jobs_response.status_code == 200 else []
                    
                    pipeline["jobs"] = jobs
                    all_pipelines.append(pipeline)
                
                if len(pipelines) < per_page:
                    break
                
                page += 1
                if page > 20:
                    break
        
        return all_pipelines
    
    return await retry_with_backoff(_fetch)


def analyze_workflow_run(run: Dict[str, Any], platform: str) -> Dict[str, Any]:
    """Анализирует один workflow run или pipeline."""
    if platform == "github":
        status = run.get("status", "unknown")
        conclusion = run.get("conclusion", "unknown")
        created_at = run.get("created_at")
        updated_at = run.get("updated_at")
        
        jobs = run.get("jobs", [])
        failed_jobs = [j for j in jobs if j.get("conclusion") == "failure"]
        cancelled_jobs = [j for j in jobs if j.get("conclusion") == "cancelled"]
        
        duration_seconds = None
        if created_at and updated_at:
            try:
                created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                duration_seconds = (updated - created).total_seconds()
            except:
                pass
        
        return {
            "id": run.get("id"),
            "status": status,
            "conclusion": conclusion,
            "duration_seconds": duration_seconds,
            "failed_jobs_count": len(failed_jobs),
            "cancelled_jobs_count": len(cancelled_jobs),
            "total_jobs": len(jobs),
            "is_success": conclusion == "success",
            "is_failure": conclusion == "failure",
            "is_cancelled": conclusion == "cancelled",
        }
    else:
        status = run.get("status", "unknown")
        created_at = run.get("created_at")
        updated_at = run.get("updated_at")
        finished_at = run.get("finished_at")
        
        jobs = run.get("jobs", [])
        failed_jobs = [j for j in jobs if j.get("status") == "failed"]
        cancelled_jobs = [j for j in jobs if j.get("status") == "canceled"]
        
        duration_seconds = None
        if created_at and finished_at:
            try:
                created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
                finished = datetime.fromisoformat(finished_at.replace("Z", "+00:00"))
                duration_seconds = (finished - created).total_seconds()
            except:
                pass
        
        return {
            "id": run.get("id"),
            "status": status,
            "duration_seconds": duration_seconds,
            "failed_jobs_count": len(failed_jobs),
            "cancelled_jobs_count": len(cancelled_jobs),
            "total_jobs": len(jobs),
            "is_success": status == "success",
            "is_failure": status == "failed",
            "is_cancelled": status == "canceled",
        }


@mcp.tool(
    name="analyze_ci_cd_health",
    description="""Анализирует здоровье CI/CD пайплайнов.
    
Инструмент выявляет проблемы:
- Низкий процент успешных сборок
- Долгое время выполнения пайплайнов
- Частые падения сборок
- Отмененные сборки
- Проблемы с конкретными джобами

Генерирует рекомендации по оптимизации CI/CD процесса.
"""
)
async def analyze_ci_cd_health(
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
    
    with TOOL_DURATION.labels(tool_name="analyze_ci_cd_health").time():
        span = tracer.start_span("analyze_ci_cd_health")
        span.set_attribute("repo", repo)
        span.set_attribute("platform", platform)
        span.set_attribute("period_days", period_days)
        
        try:
            if ctx:
                await ctx.info(f"Анализирую здоровье CI/CD для {repo} на {platform}...")
            
            if platform not in ["github", "gitlab"]:
                TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неподдерживаемая платформа"))
                raise ValueError(f"Неподдерживаемая платформа: {platform}")
            
            if period_days < 1 or period_days > 365:
                TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="error").inc()
                span.set_status(trace.Status(trace.StatusCode.ERROR, "Неверный период"))
                raise ValueError(f"Период должен быть от 1 до 365 дней, получен: {period_days}")
            
            if platform == "github":
                API_CALLS.labels(service="github", endpoint="actions/runs", status="started").inc()
                runs_data = await fetch_github_workflow_runs(repo, period_days)
                API_CALLS.labels(service="github", endpoint="actions/runs", status="success").inc()
            else:
                API_CALLS.labels(service="gitlab", endpoint="pipelines", status="started").inc()
                runs_data = await fetch_gitlab_pipelines(repo, period_days)
                API_CALLS.labels(service="gitlab", endpoint="pipelines", status="success").inc()
            
            if ctx:
                await ctx.report_progress(progress=50, total=100)
            
            if not runs_data:
                result = {
                    "repository": repo,
                    "platform": platform,
                    "period_days": period_days,
                    "total_runs": 0,
                    "success_rate": 0,
                    "average_duration_seconds": 0,
                    "issues": [],
                    "recommendations": ["Нет данных о CI/CD пайплайнах за указанный период. Убедитесь, что CI/CD настроен."],
                }
                
                formatted_text = format_analytics_result("Анализ здоровья CI/CD", result)
                
                TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="success").inc()
                span.set_status(trace.Status(trace.StatusCode.OK))
                
                return ToolResult(
                    content=[TextContent(type="text", text=formatted_text)],
                    structured_content=result,
                    meta={
                        "tool": "analyze_ci_cd_health",
                        "platform": platform,
                        "period_days": period_days,
                    }
                )
            
            runs_analysis = [analyze_workflow_run(run, platform) for run in runs_data]
            
            total_runs = len(runs_analysis)
            successful_runs = len([r for r in runs_analysis if r.get("is_success")])
            failed_runs = len([r for r in runs_analysis if r.get("is_failure")])
            cancelled_runs = len([r for r in runs_analysis if r.get("is_cancelled")])
            
            success_rate = (successful_runs / total_runs * 100) if total_runs > 0 else 0
            
            durations = [r.get("duration_seconds") for r in runs_analysis if r.get("duration_seconds")]
            avg_duration = sum(durations) / len(durations) if durations else 0
            max_duration = max(durations) if durations else 0
            
            issues = []
            if success_rate < 70:
                issues.append({
                    "type": "low_success_rate",
                    "severity": "high",
                    "message": f"Низкий процент успешных сборок: {success_rate:.1f}%",
                    "value": success_rate,
                })
            
            if avg_duration > 1800:
                issues.append({
                    "type": "long_duration",
                    "severity": "medium",
                    "message": f"Среднее время выполнения пайплайна: {avg_duration/60:.1f} минут",
                    "value": avg_duration,
                })
            
            if failed_runs > total_runs * 0.3:
                issues.append({
                    "type": "frequent_failures",
                    "severity": "high",
                    "message": f"Частые падения сборок: {failed_runs} из {total_runs}",
                    "value": failed_runs,
                })
            
            if cancelled_runs > total_runs * 0.2:
                issues.append({
                    "type": "frequent_cancellations",
                    "severity": "medium",
                    "message": f"Много отмененных сборок: {cancelled_runs} из {total_runs}",
                    "value": cancelled_runs,
                })
            
            recommendations = []
            if success_rate < 70:
                recommendations.append("Процент успешных сборок ниже 70%. Проверьте стабильность тестов и конфигурацию CI/CD.")
            if avg_duration > 1800:
                recommendations.append(f"Среднее время выполнения пайплайна {avg_duration/60:.1f} минут. Рассмотрите оптимизацию: параллелизация, кэширование зависимостей.")
            if failed_runs > total_runs * 0.3:
                recommendations.append("Частые падения сборок. Проверьте логи и выявите паттерны ошибок.")
            if cancelled_runs > total_runs * 0.2:
                recommendations.append("Много отмененных сборок. Проверьте настройки автоматической отмены и политики веток.")
            
            if not recommendations:
                recommendations.append("CI/CD пайплайны работают стабильно. Продолжайте в том же духе!")
            
            result = {
                "repository": repo,
                "platform": platform,
                "period_days": period_days,
                "total_runs": total_runs,
                "successful_runs": successful_runs,
                "failed_runs": failed_runs,
                "cancelled_runs": cancelled_runs,
                "success_rate": round(success_rate, 2),
                "average_duration_seconds": round(avg_duration, 2),
                "average_duration_minutes": round(avg_duration / 60, 2),
                "max_duration_seconds": round(max_duration, 2),
                "max_duration_minutes": round(max_duration / 60, 2),
                "issues": issues,
                "recommendations": recommendations,
                "runs_summary": runs_analysis[:10],
            }
            
            formatted_text = format_analytics_result("Анализ здоровья CI/CD", result)
            
            TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="success").inc()
            span.set_status(trace.Status(trace.StatusCode.OK))
            
            return ToolResult(
                content=[TextContent(type="text", text=formatted_text)],
                structured_content=result,
                meta={
                    "tool": "analyze_ci_cd_health",
                    "platform": platform,
                    "period_days": period_days,
                }
            )
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                result = {
                    "repository": repo,
                    "platform": platform,
                    "period_days": period_days,
                    "total_runs": 0,
                    "success_rate": 0,
                    "issues": [{
                        "type": "no_ci_cd",
                        "severity": "info",
                        "message": "CI/CD не настроен или недоступен для этого репозитория",
                    }],
                    "recommendations": ["Настройте CI/CD пайплайны для автоматизации тестирования и развертывания."],
                }
                
                formatted_text = format_analytics_result("Анализ здоровья CI/CD", result)
                
                TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="success").inc()
                span.set_status(trace.Status(trace.StatusCode.OK))
                
                return ToolResult(
                    content=[TextContent(type="text", text=formatted_text)],
                    structured_content=result,
                    meta={
                        "tool": "analyze_ci_cd_health",
                        "platform": platform,
                        "period_days": period_days,
                    }
                )
            
            error_msg = f"Ошибка API {e.response.status_code}: {e.response.text[:200]}"
            logger.error(error_msg)
            API_ERRORS.labels(service=platform, endpoint="actions/runs", error_type="http_error").inc()
            TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        except Exception as e:
            error_msg = f"Ошибка при анализе CI/CD: {str(e)}"
            logger.error(error_msg, exc_info=True)
            TOOL_CALLS.labels(tool_name="analyze_ci_cd_health", status="error").inc()
            span.set_status(trace.Status(trace.StatusCode.ERROR, error_msg))
            raise
        finally:
            span.end()

