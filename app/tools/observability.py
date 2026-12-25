import json
import time

import httpx

from app.core.config import get_settings
from langchain.tools import tool
from pydantic import BaseModel
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException


class LogQueryResult(BaseModel):
    service: str
    status: str
    logs: list[str]


class MetricQueryResult(BaseModel):
    service: str
    status: str
    metrics: dict


class DeploymentQueryResult(BaseModel):
    service: str
    status: str
    deployments: list[dict]


@tool
def get_logs(service: str) -> LogQueryResult:
    """Retrieve recent application logs for a service from Loki."""

    settings = get_settings()

    query = f'{{app={json.dumps(service)}}}'

    end = time.time()
    start = end - 3600  # Last 60 minutes

    try:
        response = httpx.get(
            f"{settings.loki_url}/loki/api/v1/query_range",
            params={
                "query": query,
                "start": str(start),
                "end": str(end),
                "limit": 100,
                "direction": "BACKWARD",
            },
            headers={
                "X-Scope-OrgID": settings.loki_tenant_id,
            },
            timeout=settings.observability_timeout_seconds,
        )

        response.raise_for_status()

        data = response.json()

        logs = []

        for stream in data.get("data", {}).get("result", []):
            for entry in stream.get("values", []):
                timestamp, log_line = entry
                logs.append(log_line)

        return LogQueryResult(
            service=service,
            status="SUCCESS",
            logs=logs,
        )

    except (httpx.HTTPError, ValueError) as exc:
        return LogQueryResult(
            service=service,
            status="ERROR",
            logs=[f"Loki query failed: {str(exc)}"],
        )


@tool
def get_metrics(service: str) -> MetricQueryResult:
    """Retrieve application performance metrics from Prometheus."""

    settings = get_settings()

    namespace = settings.prometheus_namespace

    queries = {
        "cpu_cores": (
            f'rate(container_cpu_usage_seconds_total'
            f'{{namespace="{namespace}",container="{service}"}}[5m])'
        ),
        "memory_bytes": (
            f'container_memory_working_set_bytes'
            f'{{namespace="{namespace}",container="{service}"}}'
        ),
        "restart_count": (
            f'kube_pod_container_status_restarts_total'
            f'{{namespace="{namespace}",container="{service}"}}'
        ),
    }

    metrics = {}

    try:
        with httpx.Client(
            base_url=settings.prometheus_url,
            timeout=settings.observability_timeout_seconds,
        ) as client:

            for metric_name, query in queries.items():

                response = client.get(
                    "/api/v1/query",
                    params={"query": query},
                )

                response.raise_for_status()

                result = response.json()

                if result["status"] != "success":
                    raise ValueError(
                        f"Prometheus query failed: {metric_name}"
                    )

                values = result["data"]["result"]

                if not values:
                    metrics[metric_name] = None
                    continue

                raw_value = float(values[0]["value"][1])

                if metric_name == "memory_bytes":
                    metrics[metric_name] = {
                        "bytes": raw_value,
                        "mebibytes": round(raw_value / (1024 ** 2), 2),
                    }
                elif metric_name == "cpu_cores":
                    metrics[metric_name] = {
                        "cores": round(raw_value, 6),
                        "millicores": round(raw_value * 1000, 2),
                    }
                else:
                    metrics[metric_name] = int(raw_value)

        return MetricQueryResult(
            service=service,
            status="SUCCESS",
            metrics=metrics,
        )

    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return MetricQueryResult(
            service=service,
            status="ERROR",
            metrics={"error": str(exc)},
        )


@tool
def get_deployments(service: str) -> DeploymentQueryResult:
    """Retrieve deployment and rollout information from Kubernetes."""

    settings = get_settings()
    namespace = settings.prometheus_namespace

    try:
        config.load_kube_config()

        apps_api = client.AppsV1Api()

        deployment = apps_api.read_namespaced_deployment(
            name=service,
            namespace=namespace,
        )

        selector = ",".join(
            f"{key}={value}"
            for key, value in deployment.spec.selector.match_labels.items()
        )

        replica_sets = apps_api.list_namespaced_replica_set(
            namespace=namespace,
            label_selector=selector,
        )

        deployments = []

        for replica_set in replica_sets.items:

            # Include only ReplicaSets owned by this Deployment.
            owners = replica_set.metadata.owner_references or []

            if not any(
                owner.kind == "Deployment"
                and owner.uid == deployment.metadata.uid
                for owner in owners
            ):
                continue

            containers = replica_set.spec.template.spec.containers

            deployments.append({
                "revision": (
                    replica_set.metadata.annotations or {}
                ).get("deployment.kubernetes.io/revision"),
                "created_at": (
                    replica_set.metadata.creation_timestamp.isoformat()
                    if replica_set.metadata.creation_timestamp
                    else None
                ),
                "images": [
                    container.image for container in containers
                ],
                "desired_replicas": replica_set.spec.replicas or 0,
                "ready_replicas": replica_set.status.ready_replicas or 0,
            })

        return DeploymentQueryResult(
            service=service,
            status="SUCCESS",
            deployments=[
                {
                    "deployment": deployment.metadata.name,
                    "namespace": namespace,
                    "replicas": deployment.spec.replicas,
                    "ready_replicas": (
                        deployment.status.ready_replicas or 0
                    ),
                    "available_replicas": (
                        deployment.status.available_replicas or 0
                    ),
                    "rollout_status": (
                        "AVAILABLE"
                        if (
                            deployment.status.available_replicas or 0
                        ) == (deployment.spec.replicas or 0)
                        else "DEGRADED"
                    ),
                    "replica_sets": deployments,
                }
            ],
        )

    except (
        ApiException,
        ConfigException,
        OSError,
        ValueError,
    ) as exc:
        return DeploymentQueryResult(
            service=service,
            status="ERROR",
            deployments=[{"error": str(exc)}],
        )