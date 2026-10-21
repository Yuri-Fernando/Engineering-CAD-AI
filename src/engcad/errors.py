"""Taxonomia de erros. Todo erro tem um código estável; nenhum erro vira conteúdo inventado."""

from __future__ import annotations


class EngCadError(Exception):
    """Erro de domínio com código estável e status HTTP sugerido."""

    code = "ENGCAD_ERROR"
    http_status = 400

    def __init__(self, message: str, *, code: str | None = None, details: dict | None = None):
        super().__init__(message)
        if code:
            self.code = code
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"error_code": self.code, "message": str(self), "details": self.details}


class UnsupportedFormatError(EngCadError):
    code = "UNSUPPORTED_FORMAT"
    http_status = 415


class CorruptDocumentError(EngCadError):
    code = "DXF_CORRUPT"
    http_status = 422


class UnsafeNameError(EngCadError):
    code = "UNSAFE_NAME"
    http_status = 422


class NotFoundError(EngCadError):
    code = "NOT_FOUND"
    http_status = 404


class PlanValidationError(EngCadError):
    code = "PLAN_INVALID"
    http_status = 422


class ApprovalError(EngCadError):
    code = "APPROVAL_REQUIRED"
    http_status = 403


class StaleBaseError(EngCadError):
    code = "STALE_BASE"
    http_status = 409


class VerificationError(EngCadError):
    code = "VERIFY_FAILED"
    http_status = 500


class DependencyUnavailableError(EngCadError):
    code = "MISSING_DEPENDENCY"
    http_status = 503


class CadRealNotRunError(EngCadError):
    """Adaptador de CAD comercial sem instalação/licença homologada neste ambiente."""

    code = "CAD_REAL_NOT_RUN"
    http_status = 501
