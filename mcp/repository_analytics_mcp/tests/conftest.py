"""Конфигурация pytest."""

import pytest
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

@pytest.fixture(autouse=True)
def setup_test_environment(monkeypatch):
    """Настройка тестового окружения."""
    monkeypatch.setenv("GITHUB_API_TOKEN", "test_token")
    monkeypatch.setenv("GITLAB_API_TOKEN", "test_token")
    monkeypatch.setenv("ENABLE_CACHE", "false")

