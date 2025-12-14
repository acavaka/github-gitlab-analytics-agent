#!/bin/bash

# Скрипт для запуска unit тестов с покрытием кода

set -e

echo "🧪 Запуск unit тестов с покрытием кода..."

# Переходим в директорию проекта
cd "$(dirname "$0")/.."

# Проверяем наличие pytest и pytest-cov
if ! command -v pytest &> /dev/null; then
    echo "❌ pytest не установлен. Устанавливаю..."
    pip install pytest pytest-asyncio pytest-cov
fi

# Запускаем тесты с покрытием
echo "📋 Запуск тестов с покрытием..."
pytest tests/ -v --tb=short --cov=src --cov-report=html --cov-report=term

echo "✅ Тесты завершены!"
echo "📊 Отчет о покрытии сохранен в htmlcov/index.html"

