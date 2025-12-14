# Скрипты для разработки

## Доступные скрипты

### `setup_dev_environment.sh`
Настройка окружения разработки:
- Установка зависимостей через `uv`
- Установка dev зависимостей (pytest, ruff, mypy)
- Создание `.env` файла с шаблоном

**Использование:**
```bash
chmod +x scripts/setup_dev_environment.sh
./scripts/setup_dev_environment.sh
```

### `run_tests.sh`
Запуск unit тестов:
- Проверка наличия pytest
- Запуск всех тестов из `tests/`
- Вывод результатов

**Использование:**
```bash
chmod +x scripts/run_tests.sh
./scripts/run_tests.sh
```

### `run_tests_with_coverage.sh`
Запуск unit тестов с покрытием кода:
- Запуск тестов с генерацией отчета о покрытии
- HTML отчет в `htmlcov/index.html`
- Терминальный отчет

**Использование:**
```bash
chmod +x scripts/run_tests_with_coverage.sh
./scripts/run_tests_with_coverage.sh
```

### `check_code_quality.sh`
Проверка качества кода:
- Проверка форматирования с `ruff`
- Проверка типов с `mypy`
- Вывод результатов

**Использование:**
```bash
chmod +x scripts/check_code_quality.sh
./scripts/check_code_quality.sh
```

## Требования

- Python 3.12+
- `uv` для управления зависимостями
- `pytest` для тестирования
- `ruff` для проверки форматирования (опционально)
- `mypy` для проверки типов (опционально)

## Установка зависимостей

```bash
# Установка всех зависимостей
./scripts/setup_dev_environment.sh

# Или вручную
uv pip install -e .
uv pip install pytest pytest-asyncio pytest-cov ruff mypy
```

