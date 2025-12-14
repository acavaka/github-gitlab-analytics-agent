"""Тесты для оптимизации стратегии веток."""

import pytest
from datetime import datetime, timedelta
from src.tools.optimize_branch_strategy import analyze_branch


def test_analyze_branch_stale():
    """Тест анализа мертвой ветки."""
    branch = {
        "name": "feature/old",
        "commit": {
            "commit": {
                "author": {
                    "date": (datetime.now() - timedelta(days=60)).isoformat() + "Z",
                }
            }
        },
        "ahead_by": 5,
        "behind_by": 10,
        "protected": False,
    }
    
    result = analyze_branch(branch, "github", threshold_days=30)
    
    assert result["name"] == "feature/old"
    assert result["is_stale"] is True
    assert result["days_since_update"] > 30
    assert result["has_conflicts"] is True


def test_analyze_branch_active():
    """Тест анализа активной ветки."""
    branch = {
        "name": "feature/new",
        "commit": {
            "commit": {
                "author": {
                    "date": (datetime.now() - timedelta(days=5)).isoformat() + "Z",
                }
            }
        },
        "ahead_by": 3,
        "behind_by": 2,
        "protected": False,
    }
    
    result = analyze_branch(branch, "github", threshold_days=30)
    
    assert result["name"] == "feature/new"
    assert result["is_stale"] is False
    assert result["days_since_update"] < 30
    assert result["has_conflicts"] is False


def test_analyze_branch_protected():
    """Тест анализа защищенной ветки."""
    branch = {
        "name": "main",
        "commit": {
            "commit": {
                "author": {
                    "date": (datetime.now() - timedelta(days=1)).isoformat() + "Z",
                }
            }
        },
        "ahead_by": 0,
        "behind_by": 0,
        "protected": True,
    }
    
    result = analyze_branch(branch, "github", threshold_days=30)
    
    assert result["name"] == "main"
    assert result["protected"] is True

