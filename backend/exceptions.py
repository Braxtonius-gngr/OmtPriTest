"""
Custom exception types for the OMT backend.
Provides a comprehensive exception hierarchy with specific handling and retry logic.
"""

from typing import Optional, Dict, Any
from http import HTTPStatus


class OMTError(Exception):
    """
    Base exception for all OMT-related errors.
    
    Provides structured error information including severity,
    retryability, and optional metadata.
    """
    
    def __init__(
        self,
        message: str,
        severity: str = "warning",
        retryable: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
        status_code: int = HTTPStatus.INTERNAL_SERVER_ERROR,
    ):
        self.message = message
        self.severity = severity
        self.retryable = retryable
        self.metadata = metadata or {}
        self.status_code = status_code
        super().__init__(message)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert exception to dictionary for API responses."""
        return {
            "error": f"{self.__class__.__name__}: {self.message}",
            "severity": self.severity,
            "retryable": self.retryable,
            "metadata": self.metadata,
        }
    
    def __str__(self) -> str:
        return f"{self.__class__.__name__}: {self.message} (severity={self.severity}, retryable={self.retryable})"


class GPUError(OMTError):
    """Base exception for GPU-related errors."""
    
    def __init__(
        self,
        message: str,
        severity: str = "error",
        retryable: bool = True,
        device: str = "cuda",
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=message,
            severity=severity,
            retryable=retryable,
            metadata=metadata or {"device": device},
            status_code=HTTPStatus.INSUFFICIENT_STORAGE,
        )


class GPUOutOfMemory(GPUError):
    """Raised when GPU runs out of memory."""
    
    def __init__(
        self,
        vram_used_mb: int,
        vram_total_mb: int,
        device: str = "cuda",
        metadata: Optional[Dict[str, Any]] = None,
    ):
        vram_used_gb = vram_used_mb / 1024
        vram_total_gb = vram_total_mb / 1024
        usage_pct = (vram_used_mb / vram_total_mb) * 100 if vram_total_mb > 0 else 0
        
        super().__init__(
            message=f"GPU OOM: {vram_used_gb:.1f}/{vram_total_gb:.1f} GB ({usage_pct:.1f}%)",
            severity="error",
            retryable=True,
            device=device,
            metadata=metadata or {
                "vram_used_mb": vram_used_mb,
                "vram_total_mb": vram_total_mb,
                "usage_pct": usage_pct,
            },
        )


class GPUCompilationError(GPUError):
    """Raised when GPU compilation fails."""
    
    def __init__(
        self,
        component: str,
        error: str,
        device: str = "cuda",
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"GPU compilation failed for {component}: {error}",
            severity="error",
            retryable=False,
            device=device,
            metadata=metadata or {"component": component},
        )


class ModelLoadError(OMTError):
    """Raised when model loading fails."""
    
    def __init__(
        self,
        model_id: str,
        repo_id: str,
        stage: str = "load",
        severity: str = "error",
        retryable: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Model {model_id} ({repo_id}) failed during {stage}",
            severity=severity,
            retryable=retryable,
            metadata=metadata or {
                "model_id": model_id,
                "repo_id": repo_id,
                "stage": stage,
            },
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        )


class ReferenceLoadError(OMTError):
    """Raised when reference image loading fails."""
    
    def __init__(
        self,
        reference_index: int,
        error: str,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Reference image #{reference_index} failed to load: {error}",
            severity="warning",
            retryable=True,
            metadata=metadata or {
                "reference_index": reference_index,
            },
        )


class ServiceError(OMTError):
    """Base exception for remote service errors."""
    
    def __init__(
        self,
        service: str,
        message: str,
        severity: str = "warning",
        retryable: bool = True,
        endpoint: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"{service}: {message}",
            severity=severity,
            retryable=retryable,
            metadata=metadata or {"service": service, "endpoint": endpoint},
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
        )


class RemoteServiceUnavailable(ServiceError):
    """Raised when a remote service is unavailable."""
    
    def __init__(
        self,
        service: str,
        endpoint: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            service=service,
            message="service is asleep or unreachable",
            severity="warning",
            retryable=True,
            endpoint=endpoint,
            metadata=metadata,
        )


class WriterServiceError(ServiceError):
    """Raised when the writer service (R1-70B) fails."""
    
    def __init__(
        self,
        operation: str,
        error: str,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            service="writer",
            message=f"{operation}: {error}",
            severity="warning",
            retryable=True,
            metadata=metadata or {"operation": operation},
        )


class ComfyUIError(ServiceError):
    """Raised when the ComfyUI service fails."""
    
    def __init__(
        self,
        operation: str,
        error: str,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            service="comfyui",
            message=f"{operation}: {error}",
            severity="warning",
            retryable=True,
            metadata=metadata or {"operation": operation},
        )


class GenerationError(OMTError):
    """Raised when image or video generation fails."""
    
    def __init__(
        self,
        generation_type: str,
        error: str,
        seed: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"{generation_type} generation failed: {error}",
            severity="error",
            retryable=True,
            metadata=metadata or {
                "generation_type": generation_type,
                "seed": seed,
            },
        )


class ConfigurationError(OMTError):
    """Raised when there's a configuration issue."""
    
    def __init__(
        self,
        setting: str,
        error: str,
        severity: str = "warning",
        retryable: bool = False,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Configuration error for '{setting}': {error}",
            severity=severity,
            retryable=retryable,
            metadata=metadata or {"setting": setting},
            status_code=HTTPStatus.BAD_REQUEST,
        )


class ValidationError(OMTError):
    """Raised when input validation fails."""
    
    def __init__(
        self,
        field: str,
        error: str,
        value: Optional[Any] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            message=f"Validation error for '{field}': {error}",
            severity="error",
            retryable=False,
            metadata=metadata or {"field": field, "value": value},
            status_code=HTTPStatus.BAD_REQUEST,
        )


# =============================================================================
# Exception Registry for Automatic Handling
# =============================================================================

EXCEPTION_REGISTRY: Dict[str, type] = {
    "OMTError": OMTError,
    "GPUError": GPUError,
    "GPUOutOfMemory": GPUOutOfMemory,
    "GPUCompilationError": GPUCompilationError,
    "ModelLoadError": ModelLoadError,
    "ReferenceLoadError": ReferenceLoadError,
    "ServiceError": ServiceError,
    "RemoteServiceUnavailable": RemoteServiceUnavailable,
    "WriterServiceError": WriterServiceError,
    "ComfyUIError": ComfyUIError,
    "GenerationError": GenerationError,
    "ConfigurationError": ConfigurationError,
    "ValidationError": ValidationError,
}


def get_exception_class(name: str) -> type:
    """Get exception class by name from registry."""
    return EXCEPTION_REGISTRY.get(name, OMTError)


def create_exception_from_dict(data: Dict[str, Any]) -> OMTError:
    """Recreate an exception from a dictionary (e.g., from API response)."""
    exc_type = get_exception_class(data.get("type", "OMTError"))
    
    # Extract constructor arguments based on exception type
    kwargs = {}
    
    # Handle GPUOutOfMemory specifically (has vram_used_mb, vram_total_mb)
    if data.get("type") == "GPUOutOfMemory":
        meta = data.get("metadata", {})
        # GPUOutOfMemory has specific signature: vram_used_mb, vram_total_mb, device, metadata
        # It hardcodes severity="error" and retryable=True
        kwargs["vram_used_mb"] = meta.get("vram_used_mb", 40000)
        kwargs["vram_total_mb"] = meta.get("vram_total_mb", 48000)
        # Add device if present
        if "device" in meta:
            kwargs["device"] = meta["device"]
        # GPUOutOfMemory hardcodes message, severity, retryable in super().__init__
        # So we don't pass them as kwargs
    
    # For other exceptions, use standard OMTError kwargs
    else:
        if data.get("message"):
            kwargs["message"] = data.get("message", "Unknown error")
        if data.get("severity"):
            kwargs["severity"] = data.get("severity", "warning")
        if data.get("retryable") is not None:
            kwargs["retryable"] = data.get("retryable", True)
        if data.get("metadata"):
            kwargs["metadata"] = data.get("metadata", {})
        if data.get("status_code"):
            kwargs["status_code"] = data.get("status_code", HTTPStatus.INTERNAL_SERVER_ERROR)
    
    return exc_type(**kwargs)
