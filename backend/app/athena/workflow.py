"""Athena's typed model workflow and Runtime-only text artifacts."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ModelStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    stage: Literal['proposal', 'alternative', 'review', 'synthesis']
    model_id: str
    after: tuple[str, ...] = ()


class ModelArtifact(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    stage: Literal['proposal', 'alternative', 'review']
    model_id: str
    text: str = Field(min_length=1, max_length=16_384)


class ModelInputs(BaseModel):
    model_config = ConfigDict(extra='forbid')

    artifacts: list[ModelArtifact] = Field(default_factory=list, max_length=3)


WORKFLOW_MAX_REQUESTS = 4
