"""Расширенная обработка ошибок с retry и circuit breaker."""

import asyncio
import time
from typing import Callable, Any, Optional
from functools import wraps
from enum import Enum
import httpx
from config import (
    API_RETRY_ATTEMPTS,
    API_RETRY_DELAY_SECONDS,
    logger,
)


class CircuitState(Enum):
    """Состояния circuit breaker."""
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Circuit breaker для защиты от каскадных сбоев."""
    
    def __init__(
        self,
        failure_threshold: int = 5,
        timeout: float = 60.0,
        expected_exception: type = Exception,
    ):
        self.failure_threshold = failure_threshold
        self.timeout = timeout
        self.expected_exception = expected_exception
        self.failure_count = 0
        self.last_failure_time: Optional[float] = None
        self.state = CircuitState.CLOSED
    
    def call(self, func: Callable, *args, **kwargs) -> Any:
        """Вызывает функцию с защитой circuit breaker."""
        if self.state == CircuitState.OPEN:
            if time.time() - (self.last_failure_time or 0) > self.timeout:
                self.state = CircuitState.HALF_OPEN
                logger.info("Circuit breaker: переход в HALF_OPEN")
            else:
                raise Exception("Circuit breaker is OPEN")
        
        try:
            result = func(*args, **kwargs)
            if self.state == CircuitState.HALF_OPEN:
                self.state = CircuitState.CLOSED
                self.failure_count = 0
                logger.info("Circuit breaker: восстановление, переход в CLOSED")
            return result
        except self.expected_exception as e:
            self.failure_count += 1
            self.last_failure_time = time.time()
            
            if self.failure_count >= self.failure_threshold:
                self.state = CircuitState.OPEN
                logger.warning(f"Circuit breaker: переход в OPEN после {self.failure_count} ошибок")
            
            raise


_github_circuit_breaker = CircuitBreaker(
    failure_threshold=5,
    timeout=60.0,
    expected_exception=httpx.HTTPStatusError,
)

_gitlab_circuit_breaker = CircuitBreaker(
    failure_threshold=5,
    timeout=60.0,
    expected_exception=httpx.HTTPStatusError,
)


def get_circuit_breaker(service: str) -> CircuitBreaker:
    """Получает circuit breaker для сервиса."""
    if service == "github":
        return _github_circuit_breaker
    elif service == "gitlab":
        return _gitlab_circuit_breaker
    else:
        return CircuitBreaker()


async def retry_with_backoff(
    func: Callable,
    *args,
    max_attempts: int = None,
    delay: float = None,
    backoff_factor: float = 2.0,
    **kwargs,
) -> Any:
    """
    Выполняет функцию с повторными попытками и экспоненциальной задержкой.
    
    Args:
        func: Асинхронная функция для выполнения
        max_attempts: Максимальное количество попыток
        delay: Начальная задержка в секундах
        backoff_factor: Множитель для экспоненциальной задержки
        *args, **kwargs: Аргументы для функции
        
    Returns:
        Результат выполнения функции
        
    Raises:
        Последнее исключение, если все попытки исчерпаны
    """
    max_attempts = max_attempts or API_RETRY_ATTEMPTS
    delay = delay or API_RETRY_DELAY_SECONDS
    
    last_exception = None
    
    for attempt in range(1, max_attempts + 1):
        try:
            return await func(*args, **kwargs)
        except (httpx.HTTPStatusError, httpx.RequestError, httpx.TimeoutException) as e:
            last_exception = e
            
            if attempt < max_attempts:
                wait_time = delay * (backoff_factor ** (attempt - 1))
                logger.warning(
                    f"Попытка {attempt}/{max_attempts} не удалась: {e}. "
                    f"Повтор через {wait_time:.2f} сек."
                )
                await asyncio.sleep(wait_time)
            else:
                logger.error(f"Все {max_attempts} попыток исчерпаны")
                raise
    
    if last_exception:
        raise last_exception
    
    raise Exception("Неожиданная ошибка в retry_with_backoff")


def with_retry(
    max_attempts: int = None,
    delay: float = None,
    backoff_factor: float = 2.0,
):
    """Декоратор для автоматического retry с экспоненциальной задержкой."""
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            return await retry_with_backoff(
                func,
                *args,
                max_attempts=max_attempts,
                delay=delay,
                backoff_factor=backoff_factor,
                **kwargs,
            )
        return wrapper
    return decorator

