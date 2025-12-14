#!/bin/bash

# Скрипт для запуска unit тестов

set -e

echo "🧪 Запуск unit тестов для Repository Analytics MCP..."

# Переходим в директорию проекта
cd "$(dirname "$0")/.."

# Проверяем наличие pytest
if ! command -v pytest &> /dev/null; then
    echo "❌ pytest не установлен. Устанавливаю..."
    pip install pytest pytest-asyncio
fi

# Запускаем тесты
echo "📋 Запуск тестов..."
pytest tests/ -v --tb=short

echo "✅ Тесты завершены!"

