"""Инструмент для генерации визуализаций данных."""

import json
from typing import Dict, Any, List, Union
from fastmcp import Context
from mcp.types import TextContent
from opentelemetry import trace
from pydantic import Field

from mcp_instance import mcp
from config import logger
from metrics import TOOL_CALLS, TOOL_DURATION
try:
    from fastmcp import ToolResult
except ImportError:
    from .utils import ToolResult

from .utils import format_analytics_result

tracer = trace.get_tracer(__name__)


def generate_markdown_table(headers: List[str], rows: List[List[Any]]) -> str:
    """Генерирует markdown таблицу."""
    if not rows:
        return "Нет данных для отображения"
    
    table = "| " + " | ".join(headers) + " |\n"
    table += "| " + " | ".join(["---"] * len(headers)) + " |\n"
    
    for row in rows:
        table += "| " + " | ".join(str(cell) for cell in row) + " |\n"
    
    return table


def generate_chart_ascii(data: Dict[str, float], title: str, max_width: int = 50) -> str:
    """Генерирует ASCII график."""
    if not data:
        return "Нет данных для отображения"
    
    max_value = max(data.values()) if data.values() else 1
    chart = f"\n{title}\n"
    chart += "=" * (max_width + 10) + "\n"
    
    for key, value in sorted(data.items(), key=lambda x: x[1], reverse=True):
        bar_length = int((value / max_value) * max_width) if max_value > 0 else 0
        bar = "█" * bar_length
        chart += f"{key[:20]:<20} |{bar:<{max_width}} {value:.1f}\n"
    
    return chart


@mcp.tool(
    name="generate_visualization",
    description="""Генерирует визуализации данных (графики, таблицы) для аналитики.
    
Инструмент создает markdown таблицы и ASCII графики для представления данных
в удобном для чтения формате.
"""
)
async def generate_visualization(
    data: Union[Dict[str, Any], str] = Field(
        ...,
        description="Данные для визуализации (структурированный JSON, может быть JSON строка или объект)"
    ),
    visualization_type: str = Field(
        "table",
        description="Тип визуализации: 'table', 'chart', или 'both'"
    ),
    title: str = Field(
        "Визуализация данных",
        description="Заголовок визуализации"
    ),
    ctx: Context = None
) -> ToolResult:
    """
    Генерирует визуализации данных.
    
    Args:
        data: Данные для визуализации
        visualization_type: Тип визуализации ('table', 'chart', или 'both')
        title: Заголовок визуализации
        ctx: Контекст для логирования
        
    Returns:
        ToolResult: Результат с визуализацией в markdown формате
    """
    tool_name = "generate_visualization"
    
    with tracer.start_as_current_span(tool_name) as span:
        # Парсим data если это строка JSON (для совместимости с Cloud.ru UI)
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError as e:
                raise ValueError(f"Неверный формат JSON для data: {e}")
        
        if not isinstance(data, dict):
            raise ValueError(f"data должен быть словарем, получен: {type(data)}")
        
        span.set_attribute("visualization_type", visualization_type)
        
        if ctx:
            await ctx.info(f"Генерирую визуализацию: {visualization_type}...")
            await ctx.report_progress(progress=0, total=100)
        
        TOOL_CALLS.labels(tool_name=tool_name, status="started").inc()
        
        try:
            if visualization_type not in ["table", "chart", "both"]:
                raise ValueError(f"Неподдерживаемый тип визуализации: {visualization_type}")
            
            if ctx:
                await ctx.report_progress(progress=20, total=100)
            
            visualization_parts = []
            
            if visualization_type in ["table", "both"]:
                if isinstance(data, dict):
                    for key, value in data.items():
                        if isinstance(value, list) and value:
                            if isinstance(value[0], dict):
                                headers = list(value[0].keys())
                                rows = [[row.get(h, "") for h in headers] for row in value]
                                table = generate_markdown_table(headers, rows)
                                visualization_parts.append(f"### {key}\n\n{table}\n")
                            elif isinstance(value[0], (int, float, str)):
                                table = generate_markdown_table([key], [[v] for v in value])
                                visualization_parts.append(f"### {key}\n\n{table}\n")
            
            if visualization_type in ["chart", "both"]:
                if isinstance(data, dict):
                    for key, value in data.items():
                        if isinstance(value, dict):
                            numeric_data = {k: float(v) for k, v in value.items() if isinstance(v, (int, float))}
                            if numeric_data:
                                chart = generate_chart_ascii(numeric_data, key)
                                visualization_parts.append(f"```\n{chart}\n```\n")
            
            if not visualization_parts:
                if isinstance(data, dict):
                    headers = list(data.keys())
                    rows = [[str(v) for v in data.values()]]
                    table = generate_markdown_table(headers, rows)
                    visualization_parts.append(f"### Данные\n\n{table}\n")
            
            if ctx:
                await ctx.report_progress(progress=80, total=100)
            
            visualization_text = f"# {title}\n\n" + "\n".join(visualization_parts)
            
            result = {
                "title": title,
                "type": visualization_type,
                "visualization": visualization_text,
                "data_summary": {
                    "keys": list(data.keys()) if isinstance(data, dict) else [],
                    "data_type": type(data).__name__,
                },
            }
            
            if ctx:
                await ctx.report_progress(progress=100, total=100)
                await ctx.info("Визуализация сгенерирована")
            
            TOOL_CALLS.labels(tool_name=tool_name, status="success").inc()
            span.set_attribute("success", True)
            
            return ToolResult(
                content=[TextContent(type="text", text=visualization_text)],
                structured_content=result,
                meta={
                    "tool": tool_name,
                    "visualization_type": visualization_type,
                }
            )
            
        except Exception as e:
            error_msg = f"Ошибка при генерации визуализации: {str(e)}"
            logger.error(f"{tool_name} error: {error_msg}", exc_info=True)
            TOOL_CALLS.labels(tool_name=tool_name, status="error").inc()
            span.set_attribute("success", False)
            span.set_attribute("error", str(e))
            
            if ctx:
                await ctx.info(f"{error_msg}")
            
            raise

