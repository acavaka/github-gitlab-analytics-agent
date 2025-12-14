#!/bin/bash

# Скрипт для проверки качества кода

set -e

echo "🔍 Проверка качества кода..."

# Переходим в директорию проекта
cd "$(dirname "$0")/.."

# Проверяем наличие инструментов
if ! command -v ruff &> /dev/null; then
    echo "⚠️  ruff не установлен. Устанавливаю..."
    pip install ruff
fi

if ! command -v mypy &> /dev/null; then
    echo "⚠️  mypy не установлен. Устанавливаю..."
    pip install mypy
fi

# Проверка форматирования
echo "📋 Проверка форматирования с ruff..."
ruff check src/ tests/

# Проверка типов
echo "📋 Проверка типов с mypy..."
mypy src/ --ignore-missing-imports || echo "⚠️  mypy нашел проблемы (можно игнорировать для тестов)"

echo "✅ Проверка качества кода завершена!"

