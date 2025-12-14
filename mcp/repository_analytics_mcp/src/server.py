"""MCP сервер для аналитики репозиториев с HTTP транспортом."""

import os
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv())

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter as OTLPHTTPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
OPENTELEMETRY_AVAILABLE = True

PORT = int(os.getenv("PORT", "8000"))

from mcp_instance import mcp
import fastmcp
fastmcp.settings.port = PORT
fastmcp.settings.host = "0.0.0.0"

def init_tracing():
    """Инициализация OpenTelemetry для трейсинга."""
    if not OPENTELEMETRY_AVAILABLE:
        return
        
    try:
        otel_endpoint = os.getenv("OTEL_ENDPOINT", "").strip()
        otel_service_name = os.getenv("OTEL_SERVICE_NAME", "repository-analytics-mcp")
        
        tracer_provider = TracerProvider(
            resource=Resource.create({
                "service.name": otel_service_name,
                "service.version": "1.0.0",
            })
        )
        
        if otel_endpoint:
            if otel_endpoint.startswith("http"):
                otlp_exporter = OTLPHTTPSpanExporter(endpoint=otel_endpoint)
            else:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                otlp_exporter = OTLPSpanExporter(endpoint=otel_endpoint)
            span_processor = BatchSpanProcessor(otlp_exporter)
        else:
            from opentelemetry.sdk.trace.export import ConsoleSpanExporter
            span_processor = BatchSpanProcessor(ConsoleSpanExporter())
        
        tracer_provider.add_span_processor(span_processor)
        trace.set_tracer_provider(tracer_provider)
    except Exception:
        pass

init_tracing()

from health import health_check
from tools.analyze_repository_health import analyze_repository_health
from tools.compare_repositories import compare_repositories
from tools.analyze_team_activity import analyze_team_activity
from tools.detect_technical_debt import detect_technical_debt
from tools.predict_project_health import predict_project_health
from tools.predict_delivery_risk import predict_delivery_risk
from tools.calculate_team_velocity import calculate_team_velocity
from tools.detect_code_quality_issues import detect_code_quality_issues
from tools.generate_visualization import generate_visualization
from tools.analyze_code_review_bottlenecks import analyze_code_review_bottlenecks
from tools.analyze_ci_cd_health import analyze_ci_cd_health
from tools.optimize_branch_strategy import optimize_branch_strategy
from tools.assess_release_readiness import assess_release_readiness


def main():
    """Запуск MCP сервера с HTTP транспортом."""
    try:
        mcp.run(transport="streamable-http", host="0.0.0.0", port=PORT)
    except KeyboardInterrupt:
        pass
    except Exception as e:
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()

