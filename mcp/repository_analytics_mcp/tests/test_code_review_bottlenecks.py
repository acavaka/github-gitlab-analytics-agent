"""Тесты для анализа узких мест в code review."""

import pytest
from datetime import datetime, timedelta
from src.tools.analyze_code_review_bottlenecks import analyze_pr_review_time


def test_analyze_pr_review_time_github_success():
    """Тест анализа PR с успешным ревью."""
    pr = {
        "number": 123,
        "title": "Test PR",
        "state": "closed",
        "created_at": (datetime.now() - timedelta(days=2)).isoformat() + "Z",
        "updated_at": (datetime.now() - timedelta(hours=1)).isoformat() + "Z",
        "merged_at": (datetime.now() - timedelta(hours=1)).isoformat() + "Z",
        "reviews": [
            {
                "state": "APPROVED",
                "submitted_at": (datetime.now() - timedelta(days=1)).isoformat() + "Z",
            }
        ],
        "review_comments": [{"id": 1}, {"id": 2}],
    }
    
    result = analyze_pr_review_time(pr, "github")
    
    assert result["status"] == "closed"
    assert result["has_approvals"] is True
    assert result["review_comments_count"] == 2
    assert result["review_time_hours"] is not None
    assert result["review_time_hours"] > 0


def test_analyze_pr_review_time_github_no_reviews():
    """Тест анализа PR без ревью."""
    pr = {
        "number": 124,
        "title": "Test PR",
        "state": "open",
        "created_at": (datetime.now() - timedelta(days=5)).isoformat() + "Z",
        "updated_at": (datetime.now() - timedelta(days=5)).isoformat() + "Z",
        "reviews": [],
        "review_comments": [],
    }
    
    result = analyze_pr_review_time(pr, "github")
    
    assert result["status"] == "open"
    assert result["has_approvals"] is False
    assert result["review_comments_count"] == 0
    assert result["review_time_hours"] is not None


def test_analyze_pr_review_time_gitlab():
    """Тест анализа MR для GitLab."""
    pr = {
        "iid": 125,
        "title": "Test MR",
        "state": "merged",
        "created_at": (datetime.now() - timedelta(days=1)).isoformat() + "Z",
        "updated_at": (datetime.now() - timedelta(hours=2)).isoformat() + "Z",
        "discussions": [
            {
                "notes": [
                    {
                        "created_at": (datetime.now() - timedelta(hours=12)).isoformat() + "Z",
                    }
                ]
            }
        ],
        "approvals": {
            "approved_by": [{"user": {"id": 1}}],
        },
    }
    
    result = analyze_pr_review_time(pr, "gitlab")
    
    assert result["status"] == "merged"
    assert result["has_approvals"] is True
    assert result["review_comments_count"] == 1
    assert result["review_time_hours"] is not None

