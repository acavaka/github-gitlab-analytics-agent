"""Тесты для оценки готовности к релизу."""

import pytest
from src.tools.assess_release_readiness import assess_readiness


def test_assess_readiness_ready():
    """Тест оценки готовности - готов."""
    data = {
        "critical_issues": [],
        "open_prs": [],
        "recent_runs": [
            {"conclusion": "success"},
            {"conclusion": "success"},
        ],
    }
    
    result = assess_readiness(data, "github")
    
    assert result["readiness_score"] >= 80
    assert result["readiness_level"] == "ready"
    assert len(result["blockers"]) == 0


def test_assess_readiness_not_ready_critical_issues():
    """Тест оценки готовности - не готов из-за критичных issues."""
    data = {
        "critical_issues": [
            {"number": 1, "title": "Critical bug"},
            {"number": 2, "title": "Blocker"},
        ],
        "open_prs": [],
        "recent_runs": [
            {"conclusion": "success"},
        ],
    }
    
    result = assess_readiness(data, "github")
    
    assert result["readiness_score"] < 80
    assert result["readiness_level"] in ["almost_ready", "not_ready"]
    assert len(result["blockers"]) > 0
    assert any(b["type"] == "critical_issues" for b in result["blockers"])


def test_assess_readiness_not_ready_failed_ci():
    """Тест оценки готовности - не готов из-за падающего CI."""
    data = {
        "critical_issues": [],
        "open_prs": [],
        "recent_runs": [
            {"conclusion": "failure"},
            {"conclusion": "failure"},
        ],
    }
    
    result = assess_readiness(data, "github")
    
    assert result["readiness_score"] < 100
    assert len(result["warnings"]) > 0
    assert any(w["type"] == "failed_ci" for w in result["warnings"])


def test_assess_readiness_gitlab():
    """Тест оценки готовности для GitLab."""
    data = {
        "critical_issues": [],
        "open_mrs": [],
        "recent_pipelines": [
            {"status": "success"},
            {"status": "success"},
        ],
    }
    
    result = assess_readiness(data, "gitlab")
    
    assert result["readiness_score"] >= 80
    assert result["readiness_level"] == "ready"

