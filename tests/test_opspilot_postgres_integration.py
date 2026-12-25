import asyncio
import os
from uuid import uuid4
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

from app.application.investigation.graph import (
    build_investigation_graph,
)


def test_real_opspilot_graph_postgres_resume():

    async def run_test():

        test_db_url = os.environ["TEST_DATABASE_URL"]

        test_db_url = test_db_url.replace(
            "postgresql+psycopg://",
            "postgresql://",
            1,
        ).replace("@localhost:", "@172.19.0.3:", 1)

        thread_id = f"opspilot-postgres-{uuid4()}"

        test_hypothesis = {
            "cause": "Database connection pool exhaustion.",
            "confidence": 0.85,
            "supporting_evidence_ids": ["EV-001"],
            "contradicting_evidence_ids": [],
            "missing_information": [],
        }

        test_proposal = {
            "category": "REMEDIATION",
            "action_type": "RESTART_SERVICE",
            "target": "payment-api",
            "parameters": {
                "service": "payment-api",
            },
            "justification": "Controlled PostgreSQL integration test.",
            "expected_outcome": "Service restart is proposed.",
            "risk_level": "LOW",
        }

        initial_state = {
            "incident_id": "INC-POSTGRES-001",
            "incident_description": (
                "Production API is returning HTTP 500 errors."
            ),
            "service": "payment-api",
            "evidence": [],
            "hypothesis": None,
            "remediation": None,
            "hypothesis_valid": False,
            "remediation_valid": False,
            "approval_status": "PENDING",
            "approval_decision": None,
            "status": "INVESTIGATING",
            "errors": [],
        }

        connection = None
        checkpointer = None

        try:
            # First PostgreSQL connection.
            connection = await psycopg.AsyncConnection.connect(
                test_db_url,
                autocommit=True,
                row_factory=dict_row,
            )

            checkpointer = AsyncPostgresSaver(connection)
            await checkpointer.setup()

            config = {
                "configurable": {
                    "thread_id": thread_id,
                }
            }

            with (
                patch(
                    "app.application.investigation.graph.collect_logs",
                    return_value={
                        "evidence": [{
                            "id": "EV-001",
                            "source": "logs",
                            "status": "SUCCESS",
                            "content": "Database connection timeout.",
                        }]
                    },
                ),
                patch(
                    "app.application.investigation.graph.collect_metrics",
                    return_value={
                        "evidence": [{
                            "id": "EV-002",
                            "source": "metrics",
                            "status": "SUCCESS",
                            "content": "Error rate elevated.",
                        }]
                    },
                ),
                patch(
                    "app.application.investigation.graph.collect_deployments",
                    return_value={
                        "evidence": [{
                            "id": "EV-003",
                            "source": "deployments",
                            "status": "SUCCESS",
                            "content": "Recent deployment detected.",
                        }]
                    },
                ),
                patch(
                    "app.application.investigation.graph.generate_hypothesis",
                    return_value={"hypothesis": test_hypothesis},
                ),
                patch(
                    "app.application.investigation.graph.generate_remediation",
                    return_value={"remediation": test_proposal},
                ),
            ):

                graph = build_investigation_graph(
                    checkpointer=checkpointer
                )

                result = await graph.ainvoke(
                    initial_state,
                    config=config,
                )

                snapshot = await graph.aget_state(config)
                print("\n--- CHECKPOINT INSPECTION ---")
                print("Values:", snapshot.values)
                print("Next:", snapshot.next)
                print("Tasks:", snapshot.tasks)
                print("-----------------------------\n")

                # Verify actual OpsPilot graph reached approval.
                assert "__interrupt__" in result
                assert result["hypothesis_valid"] is True
                assert result["remediation_valid"] is True

                assert (
                    result["__interrupt__"][0].value["incident_id"]
                    == "INC-POSTGRES-001"
                )

                # Verify checkpoint exists in PostgreSQL.
                checkpoint = await checkpointer.aget_tuple(config)
                assert checkpoint is not None

            # Simulate connection loss / application restart.
            await connection.close()
            connection = None
            checkpointer = None

            # Second PostgreSQL connection.
            connection = await psycopg.AsyncConnection.connect(
                test_db_url,
                autocommit=True,
                row_factory=dict_row,
            )

            checkpointer = AsyncPostgresSaver(connection)

            graph = build_investigation_graph(
                checkpointer=checkpointer
            )

            # Recover and resume the actual investigation.
            checkpoint = await checkpointer.aget_tuple(config)
            assert checkpoint is not None

            resumed_result = await graph.ainvoke(
                Command(resume={"approved": True}),
                config=config,
            )

            assert resumed_result["approval_status"] == "APPROVED"

            assert resumed_result["approval_decision"] == {
                "approved": True
            }

            assert resumed_result["remediation_valid"] is True

        finally:
            if checkpointer is not None:
                await checkpointer.adelete_thread(thread_id)

            if connection is not None:
                await connection.close()

    asyncio.run(run_test())
