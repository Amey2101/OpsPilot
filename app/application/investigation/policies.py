from app.application.investigation.schemas import (
    ActionCategory,
    RiskLevel,
)


ALLOWED_ACTIONS = {
    ActionCategory.INVESTIGATION: {
        "INSPECT_DATABASE_CONNECTIONS",
        "INSPECT_DEPLOYMENT_CONFIGURATION",
        "INSPECT_APPLICATION_LOGS",
    },
    ActionCategory.REMEDIATION: {
        "ROLLBACK_DEPLOYMENT",
        "RESTART_SERVICE",
        "SCALE_REPLICAS",
    },
}

ACTION_PARAMETERS = {
    "INSPECT_DATABASE_CONNECTIONS": {"service"},
    "INSPECT_DEPLOYMENT_CONFIGURATION": {"service", "version"},
    "INSPECT_APPLICATION_LOGS": {"service"},
    "ROLLBACK_DEPLOYMENT": {"service", "version"},
    "RESTART_SERVICE": {"service"},
    "SCALE_REPLICAS": {"service", "replicas"},
}

REQUIRED_PARAMETERS = {
    "INSPECT_DATABASE_CONNECTIONS": {"service"},
    "INSPECT_DEPLOYMENT_CONFIGURATION": {"service"},
    "INSPECT_APPLICATION_LOGS": {"service"},
    "ROLLBACK_DEPLOYMENT": {"service", "version"},
    "RESTART_SERVICE": {"service"},
    "SCALE_REPLICAS": {"service", "replicas"},
}

def validate_remediation(
    proposal: dict,
    expected_service: str,
) -> bool:
    """Validate an LLM-generated action against application policy."""

    try:
        category = ActionCategory(proposal["category"])
        risk = RiskLevel(proposal["risk_level"])
        action_type = proposal["action_type"]
        parameters = proposal["parameters"]
        target = proposal["target"]

    except (KeyError, ValueError, TypeError):
        return False

    # Check whether the action is allowlisted.
    if action_type not in ALLOWED_ACTIONS[category]:
        return False

    if not isinstance(parameters, dict):
        return False

    # Check permitted parameters.
    allowed_parameters = ACTION_PARAMETERS[action_type]
    provided_parameters = set(parameters.keys())

    if not provided_parameters.issubset(allowed_parameters):
        return False

    # Check required parameters.
    required_parameters = REQUIRED_PARAMETERS[action_type]

    if not required_parameters.issubset(provided_parameters):
        return False

    # Ensure the action targets the investigated service.
    if target != expected_service:
        return False

    if parameters.get("service") != expected_service:
        return False

    # Validate parameter values.
    if action_type in {
        "INSPECT_DEPLOYMENT_CONFIGURATION",
        "ROLLBACK_DEPLOYMENT",
    }:
        version = parameters.get("version")

        if version is not None and (
            not isinstance(version, str) or not version.strip()
        ):
            return False

    if action_type == "SCALE_REPLICAS":
        replicas = parameters.get("replicas")

        if type(replicas) is not int or not 1 <= replicas <= 10:
            return False

    # Reject high-risk remediation.
    if category == ActionCategory.REMEDIATION and risk == RiskLevel.HIGH:
        return False

    return True