"""Тесты для анализа здоровья CI/CD."""

import pytest
from datetime import datetime, timedelta
from src.tools.analyze_ci_cd_health import analyze_workflow_run


def test_analyze_workflow_run_github_success():
    """Тест анализа успешного workflow run."""
    run = {
        "id": 123,
        "status": "completed",
        "conclusion": "success",
        "created_at": (datetime.now() - timedelta(hours=1)).isoformat() + "Z",
        "updated_at": datetime.now().isoformat() + "Z",
        "jobs": [
            {"conclusion": "success"},
            {"conclusion": "success"},
        ],
    }
    
    result = analyze_workflow_run(run, "github")
    
    assert result["id"] == 123
    assert result["status"] == "completed"
    assert result["conclusion"] == "success"
    assert result["is_success"] is True
    assert result["is_failure"] is False
    assert result["failed_jobs_count"] == 0
    assert result["total_jobs"] == 2


def test_analyze_workflow_run_github_failure():
    """Тест анализа неудачного workflow run."""
    run = {
        "id": 124,
        "status": "completed",
        "conclusion": "failure",
        "created_at": (datetime.now() - timedelta(hours=1)).isoformat() + "Z",
        "updated_at": datetime.now().isoformat() + "Z",
        "jobs": [
            {"conclusion": "success"},
            {"conclusion": "failure"},
        ],
    }
    
    result = analyze_workflow_run(run, "github")
    
    assert result["is_success"] is False
    assert result["is_failure"] is True
    assert result["failed_jobs_count"] == 1


def test_analyze_workflow_run_gitlab():
    """Тест анализа пайплайна GitLab."""
    run = {
        "id": 125,
        "status": "success",
        "created_at": (datetime.now() - timedelta(hours=1)).isoformat() + "Z",
        "finished_at": datetime.now().isoformat() + "Z",
        "jobs": [
            {"status": "success"},
            {"status": "success"},
        ],
    }
    
    result = analyze_workflow_run(run, "gitlab")
    
    assert result["id"] == 125
    assert result["status"] == "success"
    assert result["is_success"] is True
    assert result["is_failure"] is False
    assert result["total_jobs"] == 2

