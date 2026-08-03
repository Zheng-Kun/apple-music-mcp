from __future__ import annotations

from typing import Any


class AppleMusicMcpError(RuntimeError):
    """Base error with a stable machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class ValidationError(AppleMusicMcpError):
    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__("VALIDATION_ERROR", message, details=details)


class PermissionDeniedError(AppleMusicMcpError):
    def __init__(self, message: str) -> None:
        super().__init__(
            "AUTOMATION_PERMISSION_DENIED",
            message,
            details={
                "remediation": (
                    "Allow the MCP client to control Music in System Settings > "
                    "Privacy & Security > Automation."
                )
            },
        )


class NotFoundError(AppleMusicMcpError):
    def __init__(self, entity: str, persistent_id: str) -> None:
        super().__init__(
            "NOT_FOUND",
            f"{entity} was not found",
            details={"entity": entity, "persistent_id": persistent_id},
        )


class StalePlanError(AppleMusicMcpError):
    def __init__(self, plan_id: str) -> None:
        super().__init__(
            "STALE_PLAN",
            "Music changed after the plan was created; create a new plan before applying",
            details={"plan_id": plan_id},
        )
