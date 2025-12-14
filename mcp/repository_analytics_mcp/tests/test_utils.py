"""Тесты для утилит."""

import pytest
from datetime import datetime
from src.tools.utils import format_analytics_result
try:
    from fastmcp import ToolResult
except ImportError:
    from src.tools.utils import ToolResult
from mcp.types import TextContent


def test_format_analytics_result_with_health_score():
    """Тест форматирования результата с health_score."""
    result = {
        "health_score": 8.5,
        "metrics": {
            "commits": 100,
            "contributors": 5,
        },
        "recommendations": ["Рекомендация 1"],
    }
    
    formatted = format_analytics_result("Test Tool", result)
    
    assert "Test Tool" in formatted
    assert "8.5/10" in formatted
    assert "100" in formatted
    assert "5" in formatted
    assert "Рекомендация 1" in formatted


def test_format_analytics_result_without_health_score():
    """Тест форматирования результата без health_score."""
    result = {
        "total_prs": 10,
        "average_time": 5.5,
    }
    
    formatted = format_analytics_result("Test Tool", result)
    
    assert "Test Tool" in formatted
    assert "10" in formatted
    assert "5.5" in formatted


def test_tool_result_creation():
    """Тест создания ToolResult."""
    result = ToolResult(
        content=[TextContent(type="text", text="Test")],
        structured_content={"key": "value"},
        meta={"tool": "test"},
    )
    
    assert len(result.content) == 1
    assert result.content[0].text == "Test"
    assert result.structured_content["key"] == "value"
    assert result.meta["tool"] == "test"

