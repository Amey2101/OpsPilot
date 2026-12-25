from datetime import datetime, timezone

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
import time
from app.core.config import get_settings


def execute_remediation(
    proposal: dict,
    expected_service: str,
) -> dict:
    """
    Execute an explicitly approved remediation action.

    Currently supports RESTART_SERVICE only.
    """

    action_type = proposal.get("action_type")
    target = proposal.get("target")
    parameters = proposal.get("parameters", {})

    # Defense-in-depth validation.
    if action_type != "RESTART_SERVICE":
        return {
            "status": "FAILED",
            "error": "Unsupported remediation action.",
        }

    if (
        target != expected_service
        or parameters.get("service") != expected_service
    ):
        return {
            "status": "FAILED",
            "error": "Remediation target does not match the incident service.",
        }

    settings = get_settings()
    namespace = settings.prometheus_namespace

    try:
        config.load_kube_config()

        apps_api = client.AppsV1Api()

        deployment = apps_api.read_namespaced_deployment(
            name=expected_service,
            namespace=namespace,
        )

        if not deployment.spec.replicas:
            return {
                "status": "FAILED",
                "error": "Cannot restart a Deployment with zero replicas.",
            }

        restart_timestamp = datetime.now(
            timezone.utc
        ).isoformat()

        apps_api.patch_namespaced_deployment(
            name=expected_service,
            namespace=namespace,
            body={
                "spec": {
                    "template": {
                        "metadata": {
                            "annotations": {
                                "kubectl.kubernetes.io/restartedAt":
                                    restart_timestamp
                            }
                        }
                    }
                }
            },
        )

        return {
            "status": "SUCCESS",
            "action": action_type,
            "deployment": expected_service,
            "namespace": namespace,
            "message": "Deployment restart successfully requested.",
        }

    except (
        ApiException,
        ConfigException,
        OSError,
        ValueError,
    ) as exc:
        return {
            "status": "FAILED",
            "error": str(exc),
        }

def verify_remediation(
    service: str,
    timeout_seconds: int = 120,
) -> dict:
    """Verify that a Kubernetes Deployment rollout completed."""

    settings = get_settings()
    namespace = settings.prometheus_namespace

    try:
        config.load_kube_config()
        apps_api = client.AppsV1Api()

        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:
            deployment = apps_api.read_namespaced_deployment(
                name=service,
                namespace=namespace,
            )

            desired = deployment.spec.replicas or 0
            status = deployment.status

            updated = status.updated_replicas or 0
            available = status.available_replicas or 0
            unavailable = status.unavailable_replicas or 0

            rollout_complete = (
                status.observed_generation is not None
                and status.observed_generation >= deployment.metadata.generation
                and updated == desired
                and available == desired
                and unavailable == 0
            )

            if rollout_complete:
                return {
                    "status": "VERIFIED",
                    "deployment": service,
                    "namespace": namespace,
                    "desired_replicas": desired,
                    "updated_replicas": updated,
                    "available_replicas": available,
                }

            time.sleep(3)

        return {
            "status": "FAILED",
            "deployment": service,
            "error": "Deployment rollout verification timed out.",
        }

    except (
        ApiException,
        ConfigException,
        OSError,
        ValueError,
    ) as exc:
        return {
            "status": "FAILED",
            "deployment": service,
            "error": str(exc),
        }