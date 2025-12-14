# Используем официальный образ Python 3.13 slim для минимального размера
FROM python:3.13-slim

# Устанавливаем рабочую директорию
WORKDIR /app

# Устанавливаем системные зависимости и uv в одном слое для оптимизации
RUN apt-get update && apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

# Копируем файлы конфигурации и исходный код для установки пакета
COPY pyproject.toml ./
COPY README.md ./
COPY src/ ./src/

# Устанавливаем зависимости через uv pip (не требует lock файла)
# Используем -e для editable install, чтобы изменения в src/ были видны
RUN uv pip install --system -e .

# Создаем непривилегированного пользователя для безопасности
RUN useradd --create-home --shell /bin/bash --uid 1000 mcp && \
    chown -R mcp:mcp /app

# Переключаемся на непривилегированного пользователя
USER mcp

# Открываем порт для MCP сервера (см. server.py → 8000)
EXPOSE 8000

# Устанавливаем переменные окружения для оптимальной работы Python
ENV PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=random

# Команда запуска сервера - точно так же, как локально
CMD ["python", "src/server.py"]

