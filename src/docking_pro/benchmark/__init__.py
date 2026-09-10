"""Pro+ Benchmark / enrichment pack (feature-gated).

Gate pack capabilities with ``Feature.BENCHMARK_PACK`` (Pro and Enterprise).
Reuses ``chemistry.vs_metrics`` and redock sidecars — does not reimplement them.

Preferred Chat imports::

    from docking_pro.benchmark.report import BenchmarkReport
    from docking_pro.benchmark.pipeline import (
        build_benchmark_report,
        build_demo_benchmark_report,
        attach_redock,
        template_from_scores,
    )
    from docking_pro.benchmark.demo_data import load_demo_labels, DEMO_BANNER
    from docking_pro.benchmark.export import (
        report_to_markdown,
        report_to_pdf_bytes,
        to_markdown,
        to_pdf,
    )
"""

from __future__ import annotations

from docking_pro.benchmark.demo_data import DEMO_BANNER, IS_DEMO, load_demo_labels
from docking_pro.benchmark.export import (
    report_to_markdown,
    report_to_pdf_bytes,
    to_markdown,
    to_pdf,
)
from docking_pro.benchmark.pipeline import (
    attach_redock,
    build_benchmark_report,
    build_demo_benchmark_report,
    merge_uploaded_labels,
    template_from_scores,
)
from docking_pro.benchmark.report import BenchmarkReport

__all__ = [
    "BenchmarkReport",
    "DEMO_BANNER",
    "IS_DEMO",
    "attach_redock",
    "build_benchmark_report",
    "build_demo_benchmark_report",
    "load_demo_labels",
    "merge_uploaded_labels",
    "report_to_markdown",
    "report_to_pdf_bytes",
    "template_from_scores",
    "to_markdown",
    "to_pdf",
]
