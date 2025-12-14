"""Тесты для retry механизма."""

import pytest
import asyncio
from src.tools.retry import retry_with_backoff, CircuitBreaker, CircuitState


@pytest.mark.asyncio
async def test_retry_success():
    """Тест успешного выполнения без retry."""
    call_count = 0
    
    async def test_func():
        nonlocal call_count
        call_count += 1
        return "success"
    
    result = await retry_with_backoff(test_func)
    
    assert result == "success"
    assert call_count == 1


@pytest.mark.asyncio
async def test_retry_on_failure():
    """Тест retry при ошибке."""
    call_count = 0
    
    async def test_func():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise Exception("Temporary error")
        return "success"
    
    result = await retry_with_backoff(test_func, max_attempts=3)
    
    assert result == "success"
    assert call_count == 3


@pytest.mark.asyncio
async def test_retry_max_attempts():
    """Тест превышения максимального количества попыток."""
    call_count = 0
    
    async def test_func():
        nonlocal call_count
        call_count += 1
        raise Exception("Permanent error")
    
    with pytest.raises(Exception, match="Permanent error"):
        await retry_with_backoff(test_func, max_attempts=3)
    
    assert call_count == 3


def test_circuit_breaker_closed():
    """Тест circuit breaker в закрытом состоянии."""
    cb = CircuitBreaker(failure_threshold=3, timeout=60)
    
    assert cb.state == CircuitState.CLOSED
    assert cb.call(lambda: "success") == "success"


def test_circuit_breaker_open():
    """Тест circuit breaker в открытом состоянии."""
    cb = CircuitBreaker(failure_threshold=2, timeout=60)
    
    def failing_func():
        raise Exception("Error")
    
    with pytest.raises(Exception):
        cb.call(failing_func)
    
    with pytest.raises(Exception):
        cb.call(failing_func)
    
    assert cb.state == CircuitState.OPEN
    
    with pytest.raises(Exception, match="Circuit breaker is OPEN"):
        cb.call(lambda: "should not execute")

