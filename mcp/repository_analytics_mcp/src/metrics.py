"""Метрики Prometheus для Repository Analytics MCP сервера."""

from prometheus_client import Counter, Histogram

TOOL_CALLS = Counter(
    "tool_calls_total",
    "Общее количество вызовов инструментов",
    ["tool_name", "status"],
)

API_CALLS = Counter(
    "api_calls_total",
    "Вызовы API инструментов",
    ["service", "endpoint", "status"],
)

API_ERRORS = Counter(
    "api_errors_total",
    "Количество ошибок API",
    ["service", "endpoint", "error_type"],
)

TOOL_DURATION = Histogram(
    "tool_duration_seconds",
    "Длительность выполнения инструментов",
    ["tool_name"],
)

API_DURATION = Histogram(
    "api_duration_seconds",
    "Длительность API запросов",
    ["service", "endpoint"],
)

CACHE_HITS = Counter(
    "cache_hits_total",
    "Количество попаданий в кэш",
    ["cache_type"],
)

CACHE_MISSES = Counter(
    "cache_misses_total",
    "Количество промахов кэша",
    ["cache_type"],
)

