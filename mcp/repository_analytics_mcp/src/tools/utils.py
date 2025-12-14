"""Утилиты для MCP инструментов аналитики репозиториев."""

from typing import Dict, Any, Sequence
from dataclasses import dataclass

from mcp.types import TextContent

try:
    from fastmcp import ToolResult
except ImportError:
    @dataclass
    class ToolResult:
        """Обёртка для ToolResult если он не доступен в fastmcp."""
        content: Sequence[TextContent]
        structured_content: Dict[str, Any] | None = None
        meta: Dict[str, Any] | None = None


def format_analytics_result(result: Dict[str, Any], tool_name: str) -> str:
    """
    Форматирует результат аналитики репозитория в человеко-читаемый текст.
    
    Args:
        result: Результат аналитики
        tool_name: Имя инструмента для контекста
        
    Returns:
        Отформатированная строка с результатами
    """
    formatted = f"## Результаты аналитики ({tool_name})\n\n"
    
    if "health_score" in result:
        formatted += f"**Здоровье проекта:** {result['health_score']}/10\n\n"
    
    if "metrics" in result:
        formatted += "### Метрики\n"
        metrics = result["metrics"]
        if "commits" in metrics:
            formatted += f"- **Коммиты:** {metrics['commits']}\n"
        if "contributors" in metrics:
            formatted += f"- **Контрибьюторы:** {metrics['contributors']}\n"
        if "open_issues" in metrics:
            formatted += f"- **Открытые issues:** {metrics['open_issues']}\n"
        if "open_prs" in metrics or "open_mrs" in metrics:
            prs = metrics.get("open_prs") or metrics.get("open_mrs", 0)
            formatted += f"- **Открытые PR/MR:** {prs}\n"
        formatted += "\n"
    
    if "problems" in result and result["problems"]:
        formatted += "### Проблемы\n"
        for problem in result["problems"]:
            formatted += f"- {problem}\n"
        formatted += "\n"
    
    if "recommendations" in result and result["recommendations"]:
        formatted += "### Рекомендации\n"
        for rec in result["recommendations"]:
            formatted += f"- {rec}\n"
        formatted += "\n"
    
    if "comparison" in result:
        formatted += "### Сравнение\n"
        comparison = result["comparison"]
        if "differences" in comparison:
            formatted += "**Различия:**\n"
            for diff in comparison["differences"]:
                formatted += f"- {diff}\n"
        formatted += "\n"
    
    if "forecast" in result:
        formatted += "### Прогноз\n"
        forecast = result["forecast"]
        for period, value in forecast.items():
            formatted += f"- **{period}:** {value}\n"
        formatted += "\n"
    
    if "insights" in result and result["insights"]:
        formatted += "### Инсайты\n"
        for insight in result["insights"]:
            formatted += f"- {insight}\n"
        formatted += "\n"
    
    return formatted

