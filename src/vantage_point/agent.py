"""Integration point for the forthcoming answer agent."""

from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Answer, Query, User


def answer(query: Query, user: User, config: AppConfig) -> Answer:
    """The agent must retrieve evidence through Repository.search_chunks before calling an LLM."""
    raise NotImplementedError("The answer agent has not been implemented yet")
