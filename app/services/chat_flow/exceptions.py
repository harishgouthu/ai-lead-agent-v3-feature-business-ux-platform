from __future__ import annotations


class ChatFlowError(Exception):
    """
    Base exception for all guided flow errors.
    """


class FlowNotFoundError(ChatFlowError):
    """
    Raised when no matching flow template can be found.
    """


class FlowTemplateInactiveError(ChatFlowError):
    """
    Raised when a flow template exists but is inactive.
    """


class FlowSessionNotFoundError(ChatFlowError):
    """
    Raised when flow session cannot be found.
    """


class ActiveFlowAlreadyExistsError(ChatFlowError):
    """
    Raised when attempting to start a new flow while
    another active flow already exists.
    """


class FlowCompletedError(ChatFlowError):
    """
    Raised when user attempts to continue a completed flow.
    """


class FlowAbandonedError(ChatFlowError):
    """
    Raised when user attempts to continue an abandoned flow.
    """


class FlowPausedError(ChatFlowError):
    """
    Raised when user attempts to answer a paused flow.
    """


class FlowStepNotFoundError(ChatFlowError):
    """
    Raised when requested step does not exist.
    """


class InvalidFlowStepError(ChatFlowError):
    """
    Raised when flow step definition is invalid.
    """


class FlowValidationError(ChatFlowError):
    """
    Raised when user answer fails validation.
    """

    def __init__(
        self,
        message: str,
        *,
        field_name: str | None = None,
    ) -> None:
        super().__init__(message)
        self.field_name = field_name


class DynamicOptionSourceError(ChatFlowError):
    """
    Raised when dynamic option source cannot be resolved.
    """


class DynamicOptionResolutionError(ChatFlowError):
    """
    Raised when dynamic options retrieval fails.
    """


class FlowConfigurationError(ChatFlowError):
    """
    Raised when flow template configuration is invalid.
    """


class FlowStateError(ChatFlowError):
    """
    Raised when flow state is inconsistent.
    """


class UnsupportedInputTypeError(ChatFlowError):
    """
    Raised when step input_type is not supported.
    """


class StepRequiredError(FlowValidationError):
    """
    Raised when required field is missing.
    """

    def __init__(
        self,
        field_name: str,
    ) -> None:
        super().__init__(
            f"'{field_name}' is required.",
            field_name=field_name,
        )