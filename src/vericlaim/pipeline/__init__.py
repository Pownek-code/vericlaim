"""Pipeline (layer 4): the orchestrator, the stage runner and the wiring container."""

from vericlaim.pipeline.orchestrator import ClaimPipeline, PipelineResult
from vericlaim.pipeline.runner import StageOutcome, StageRunner
from vericlaim.pipeline.wiring import Container, Settings

__all__ = [
    "ClaimPipeline",
    "Container",
    "PipelineResult",
    "Settings",
    "StageOutcome",
    "StageRunner",
]
