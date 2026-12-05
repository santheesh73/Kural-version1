"""Domain errors. Messages must never include secret or PII values."""


class KuralError(Exception):
    """Base error."""


class ConfigError(KuralError):
    pass


class SkillValidationError(KuralError):
    pass


class SkillSignatureError(KuralError):
    pass


class TokenError(KuralError):
    pass


class PolicyError(KuralError):
    pass


class PlannerValidationError(KuralError):
    pass


class AuditChainError(KuralError):
    pass
