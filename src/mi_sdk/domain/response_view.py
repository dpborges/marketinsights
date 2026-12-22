"""Response views shared by every Market Insights service that offers them."""

from enum import Enum


class ResponseView(str, Enum):
    """`standard`: full numbers for applications. `llm`: analysis-first, token-lean."""

    STANDARD = "standard"
    LLM = "llm"
