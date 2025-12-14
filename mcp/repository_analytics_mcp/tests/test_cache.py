"""Тесты для кэширования."""

import pytest
import asyncio
from src.tools.cache import cached, clear_cache


@pytest.mark.asyncio
async def test_cache_hit():
    """Тест попадания в кэш."""
    call_count = 0
    
    @cached
    async def test_func(value: int) -> int:
        nonlocal call_count
        call_count += 1
        return value * 2
    
    result1 = await test_func(5)
    result2 = await test_func(5)
    
    assert result1 == 10
    assert result2 == 10
    assert call_count == 1


@pytest.mark.asyncio
async def test_cache_miss():
    """Тест промаха кэша."""
    call_count = 0
    
    @cached
    async def test_func(value: int) -> int:
        nonlocal call_count
        call_count += 1
        return value * 2
    
    result1 = await test_func(5)
    result2 = await test_func(10)
    
    assert result1 == 10
    assert result2 == 20
    assert call_count == 2


@pytest.mark.asyncio
async def test_cache_clear():
    """Тест очистки кэша."""
    call_count = 0
    
    @cached
    async def test_func(value: int) -> int:
        nonlocal call_count
        call_count += 1
        return value * 2
    
    await test_func(5)
    clear_cache()
    await test_func(5)
    
    assert call_count == 2

