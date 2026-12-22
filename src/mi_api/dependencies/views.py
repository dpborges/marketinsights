"""Shared `view` query parameter (standard | llm) for routes that offer both views."""

from typing import Annotated

from fastapi import Query

from mi_sdk.domain.response_view import ResponseView


def get_response_view(
    view: Annotated[
        ResponseView,
        Query(
            description=(
                "standard (default): the full response. llm: analysis-first, token-lean, "
                "with a definitions block and the evidence behind each conclusion."
            ),
        ),
    ] = ResponseView.STANDARD,
) -> ResponseView:
    return view
