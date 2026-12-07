"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

from __future__ import annotations

import os

from mcp.server.mcpserver import MCPServer

from hooli_agents.context_analyst import checkpoint_lib as lib

mcp = MCPServer("checkpoint_tools")


@mcp.tool()
def get_checkpoint() -> dict:
    """What an answer about a business number must prove before you reply, and how it is checked."""
    return lib.required_receipt()


@mcp.tool()
def submit_answer_receipt(
    question: str,
    answer: str,
    numbers_cited: list[float],
    context_commit: str,
    metric: str = "",
    definition_from: str = "",
    group_by: list[str] | None = None,
    filters: list[dict] | None = None,
    no_definition_reason: str = "",
) -> dict:
    """Submit the receipt for your answer. If it is rejected, fix what the feedback says and submit again.
    Reply to the person only after it is accepted."""
    receipt = {
        "question": question,
        "answer": answer,
        "numbers_cited": numbers_cited,
        "context_commit": context_commit,
        "metric": metric,
        "definition_from": definition_from,
        "group_by": group_by or [],
        "filters": filters or [],
        "no_definition_reason": no_definition_reason,
    }
    return lib.submit(receipt, run_id=os.environ.get("RECEIPT_RUN_ID", ""))


if __name__ == "__main__":
    mcp.run()
