"""The answer agent: a tool-calling loop over an LLMProvider, with authorization and
verification owned by code. ``answer`` is the integration point the /ask route calls;
``run`` returns the full trace for evaluation."""

from vantage_point.agent.loop import AgentResult, run
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Answer, Query, User
from vantage_point.core.llm import LLMProvider
from vantage_point.db.repository import Repository


def answer(
    query: Query, user: User, config: AppConfig, *, repository: Repository, llm: LLMProvider
) -> Answer:
    """Retrieve evidence through the SQL-authorized repository, then answer for the persona."""
    return run(query, user, config, repository=repository, llm=llm).answer


__all__ = ["AgentResult", "answer", "run"]
