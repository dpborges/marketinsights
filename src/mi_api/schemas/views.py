"""Shared base pieces for view=llm response models."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class LlmModel(BaseModel):
    """camelCase on the wire, snake_case in Python (project naming rule)."""

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


class LlmError(LlmModel):
    symbol: str | None
    message: str | None


class LlmEnvelope(LlmModel):
    """Common fields of every view=llm response."""

    view: Literal["llm"]
    definitions: dict[str, Any]
    errors: list[LlmError]
