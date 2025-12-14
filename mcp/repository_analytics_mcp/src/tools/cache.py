"""Кэширование для API запросов."""

import hashlib
import json
import time
from typing import Any, Optional, Callable
from functools import wraps
from config import CACHE_TTL_SECONDS, ENABLE_CACHE, logger

_cache: dict[str, tuple[Any, float]] = {}


def _make_cache_key(*args, **kwargs) -> str:
    """Создает ключ кэша из аргументов."""
    key_data = {
        "args": args,
        "kwargs": kwargs,
    }
    key_str = json.dumps(key_data, sort_keys=True, default=str)
    return hashlib.md5(key_str.encode()).hexdigest()


def get_from_cache(key: str) -> Optional[Any]:
    """Получает значение из кэша, если оно не устарело."""
    if not ENABLE_CACHE or key not in _cache:
        return None
    
    value, timestamp = _cache[key]
    
    if time.time() - timestamp > CACHE_TTL_SECONDS:
        del _cache[key]
        return None
    
    logger.debug(f"Cache hit: {key}")
    return value


def set_to_cache(key: str, value: Any) -> None:
    """Сохраняет значение в кэш."""
    if not ENABLE_CACHE:
        return
    
    _cache[key] = (value, time.time())
    logger.debug(f"Cache set: {key}")


def clear_cache() -> None:
    """Очищает весь кэш."""
    _cache.clear()
    logger.info("Cache cleared")


def cached(func: Callable) -> Callable:
    """Декоратор для кэширования результатов функции."""
    @wraps(func)
    async def wrapper(*args, **kwargs):
        cache_key = _make_cache_key(func.__name__, *args, **kwargs)
        cached_value = get_from_cache(cache_key)
        if cached_value is not None:
            return cached_value
        
        result = await func(*args, **kwargs)
        set_to_cache(cache_key, result)
        return result
    
    return wrapper

