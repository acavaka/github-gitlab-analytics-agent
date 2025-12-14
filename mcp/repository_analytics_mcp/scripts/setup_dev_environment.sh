#!/bin/bash

# Скрипт для настройки окружения разработки

set -e

echo "🔧 Настройка окружения разработки..."

# Переходим в директорию проекта
cd "$(dirname "$0")/.."

# Проверяем наличие uv
if ! command -v uv &> /dev/null; then
    echo "❌ uv не установлен. Установите uv: https://github.com/astral-sh/uv"
    exit 1
fi

# Устанавливаем зависимости
echo "📦 Установка зависимостей..."
uv pip install -e ".[dev]"

# Устанавливаем dev зависимости
echo "📦 Установка dev зависимостей..."
uv pip install pytest pytest-asyncio pytest-cov ruff mypy

# Создаем .env файл если его нет
if [ ! -f .env ]; then
    echo "📝 Создание .env файла..."
    cat > .env << EOF
# GitHub API
GITHUB_API_TOKEN=

# GitLab API
GITLAB_API_TOKEN=

# Настройки
LOG_LEVEL=INFO
PORT=8000
ENABLE_CACHE=true
CACHE_TTL_SECONDS=300
EOF
    echo "✅ .env файл создан. Заполните токены!"
fi

echo "✅ Окружение разработки настроено!"

