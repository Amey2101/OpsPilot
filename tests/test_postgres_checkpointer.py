import asyncio
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command


def approval_node(state):
    decision = interrupt({
        "message": "Human approval required.",
        "proposal": state["proposal"],
    })

    return {
        "approval_status": (
            "APPROVED" if decision["approved"] else "REJECTED"
        )
    }


def build_graph(checkpointer):
    builder = StateGraph(dict)

    builder.add_node("request_approval", approval_node)

    builder.add_edge(START, "request_approval")
    builder.add_edge("request_approval", END)

    return builder.compile(checkpointer=checkpointer)


def test_postgres_checkpoint_survives_connection_restart():
    async def run_test():
        test_db_url = os.environ["TEST_DATABASE_URL"]

        # Convert SQLAlchemy URL to psycopg-compatible URL.
        test_db_url = test_db_url.replace(
            "postgresql+psycopg://",
            "postgresql://",
            1,
        ).replace("@localhost:", "@172.19.0.3:", 1)

        thread_id = f"postgres-hitl-{uuid4()}"

        # First connection: create checkpoint and interrupt.
        connection = await psycopg.AsyncConnection.connect(
            test_db_url,
            autocommit=True,
            row_factory=dict_row,
        )

        try:
            checkpointer = AsyncPostgresSaver(connection)
            await checkpointer.setup()

            graph = build_graph(checkpointer)

            config = {
                "configurable": {
                    "thread_id": thread_id,
                }
            }

            result = await graph.ainvoke(
                {
                    "proposal": {
                        "action_type": "RESTART_SERVICE",
                        "target": "payment-api",
                    }
                },
                config=config,
            )

            assert "__interrupt__" in result

            checkpoint = await checkpointer.aget_tuple(config)
            assert checkpoint is not None

        finally:
            await connection.close()

        # Second connection: recover checkpoint and resume.
        connection = await psycopg.AsyncConnection.connect(
            test_db_url,
            autocommit=True,
            row_factory=dict_row,
        )

        try:
            checkpointer = AsyncPostgresSaver(connection)
            graph = build_graph(checkpointer)

            checkpoint = await checkpointer.aget_tuple(config)
            assert checkpoint is not None

            result = await graph.ainvoke(
                Command(resume={"approved": True}),
                config=config,
            )

            assert result["approval_status"] == "APPROVED"

        finally:
            # Remove only this test's checkpoint data.
            await checkpointer.adelete_thread(thread_id)
            await connection.close()

    asyncio.run(run_test())
