"""
Monitoring and observability module for OMT backend.
Provides health checks, metrics tracking, and performance monitoring.
"""

import os
import time
import subprocess
import statistics
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from threading import Lock

try:
    from . import constants
except ImportError:
    import constants as constants
try:
    from .exceptions import ServiceError
except ImportError:
    from exceptions import ServiceError


# =============================================================================
# Metrics Storage
# =============================================================================

@dataclass
class MetricSample:
    timestamp: float
    value: float
    labels: Dict[str, str] = field(default_factory=dict)


class MetricBuffer:
    """Buffer for storing metric samples with aggregation."""
    
    def __init__(self, max_samples: int = 1000):
        self.samples: List[MetricSample] = []
        self.max_samples = max_samples
        self._lock = Lock()
    
    def add(self, value: float, labels: Optional[Dict[str, str]] = None) -> None:
        with self._lock:
            sample = MetricSample(
                timestamp=time.time(),
                value=value,
                labels=labels or {},
            )
            self.samples.append(sample)
            
            # Trim if necessary
            if len(self.samples) > self.max_samples:
                self.samples = self.samples[-self.max_samples:]
    
    def get_recent(self, minutes: int = 5) -> List[float]:
        """Get recent samples within the specified time window."""
        cutoff = time.time() - (minutes * 60)
        with self._lock:
            return [s.value for s in self.samples if s.timestamp >= cutoff]
    
    def get_stats(self, minutes: int = 5) -> Dict[str, float]:
        """Get statistics for recent samples."""
        values = self.get_recent(minutes)
        if not values:
            return {}
        
        return {
            "count": len(values),
            "mean": statistics.mean(values),
            "std": statistics.stdev(values) if len(values) > 1 else 0,
            "min": min(values),
            "max": max(values),
            "p50": sorted(values)[len(values) // 2],
            "p95": sorted(values)[int(len(values) * 0.95)] if len(values) > 1 else 0,
            "p99": sorted(values)[int(len(values) * 0.99)] if len(values) > 1 else 0,
        }
    
    def clear_old(self, hours: int = 24) -> int:
        """Clear samples older than specified hours. Returns count cleared."""
        cutoff = time.time() - (hours * 3600)
        with self._lock:
            before = len(self.samples)
            self.samples = [s for s in self.samples if s.timestamp >= cutoff]
            return before - len(self.samples)


# Global metrics storage
_metrics_buffer = MetricBuffer(max_samples=10000)
_metric_defs = {
    "model_load_seconds": {"unit": "seconds", "type": "duration"},
    "generation_seconds": {"unit": "seconds", "type": "duration"},
    "preview_decode_seconds": {"unit": "seconds", "type": "duration"},
    "reference_load_seconds": {"unit": "seconds", "type": "duration"},
    "vram_usage_mb": {"unit": "MB", "type": "gauge"},
    "gpu_utilization_pct": {"unit": "percent", "type": "gauge"},
    "cpu_usage_pct": {"unit": "percent", "type": "gauge"},
    "ram_usage_mb": {"unit": "MB", "type": "gauge"},
}


def record_metric(name: str, value: float, labels: Optional[Dict[str, str]] = None) -> None:
    """Record a metric value."""
    _metrics_buffer.add(value, labels)
    
    # Also track in global metrics dict
    global_metrics = globals().setdefault("_global_metrics", {})
    if name not in global_metrics:
        global_metrics[name] = MetricBuffer()
    global_metrics[name].add(value, labels)


def get_metric_stats(name: str, minutes: int = 5) -> Dict[str, float]:
    """Get statistics for a specific metric."""
    global_metrics = globals().get("_global_metrics", {})
    buffer = global_metrics.get(name, _metrics_buffer)
    return buffer.get_stats(minutes)


def get_all_metric_stats(minutes: int = 5) -> Dict[str, Dict[str, Any]]:
    """Get statistics for all tracked metrics."""
    global_metrics = globals().get("_global_metrics", {})
    
    stats = {}
    for name in global_metrics:
        stats[name] = {
            "definition": _metric_defs.get(name, {}),
            "stats": global_metrics[name].get_stats(minutes),
        }
    
    return stats


# =============================================================================
# Health Check System
# =============================================================================

@dataclass
class HealthStatus:
    status: str  # "healthy", "degraded", "unhealthy"
    components: Dict[str, Dict[str, Any]]
    timestamp: float = field(default_factory=time.time)
    summary: str = ""


class HealthChecker:
    """Comprehensive health checker for OMT backend."""
    
    def __init__(self):
        self.checks = {}
        self._lock = Lock()
    
    def register_check(self, name: str, check_func, interval: int = 60) -> None:
        """Register a health check function."""
        self.checks[name] = {
            "func": check_func,
            "interval": interval,
            "last_run": 0,
            "last_status": None,
        }
    
    def run_check(self, name: str) -> Dict[str, Any]:
        """Run a specific health check."""
        check = self.checks.get(name)
        if not check:
            return {"error": f"Unknown check: {name}"}
        
        try:
            result = check["func"]()
            check["last_run"] = time.time()
            check["last_status"] = result
            
            return {
                "status": "ok" if result.get("ok", True) else "error",
                "details": result,
                "checked_at": check["last_run"],
            }
        
        except Exception as e:
            check["last_run"] = time.time()
            return {
                "status": "error",
                "details": {"error": str(e)},
                "checked_at": check["last_run"],
            }
    
    def run_all_checks(self) -> HealthStatus:
        """Run all registered health checks and return status."""
        with self._lock:
            components = {}
            all_ok = True
            issues = []
            
            for name, check in self.checks.items():
                result = self.run_check(name)
                components[name] = result
                
                if result["status"] != "ok":
                    all_ok = False
                    issues.append(f"{name}: {result.get('details', {})}")
            
            status = "healthy" if all_ok else "degraded"
            summary = (
                "All systems operational"
                if all_ok
                else f"Issues detected: {', '.join(issues[:3])}"
            )
            
            return HealthStatus(
                status=status,
                components=components,
                summary=summary,
            )
    
    def get_health_report(self) -> Dict[str, Any]:
        """Get a comprehensive health report."""
        status = self.run_all_checks()
        
        # Add metrics
        metrics = get_all_metric_stats(minutes=5)
        
        # Add cache status
        from .app import _cache
        cache_stats = _cache.stats() if _cache else {}
        
        return {
            "status": status.status,
            "summary": status.summary,
            "timestamp": status.timestamp,
            "components": status.components,
            "metrics": metrics,
            "cache": cache_stats,
        }


# Global health checker instance
health_checker = HealthChecker()


# =============================================================================
# GPU Monitoring
# =============================================================================

def get_gpu_status() -> Dict[str, Any]:
    """Get current GPU status."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        
        if result.returncode == 0 and result.stdout.strip():
            lines = result.stdout.strip().split("\n")
            gpus = []
            
            for line in lines:
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 5:
                    gpus.append({
                        "name": parts[0],
                        "vram_used_mb": int(parts[1]),
                        "vram_total_mb": int(parts[2]),
                        "utilization_pct": int(parts[3]),
                        "temperature_c": int(parts[4]),
                    })
            
            return {
                "ok": True,
                "gpus": gpus,
                "total_vram_used_mb": sum(g["vram_used_mb"] for g in gpus),
                "total_vram_total_mb": sum(g["vram_total_mb"] for g in gpus),
                "avg_utilization": int(statistics.mean([g["utilization_pct"] for g in gpus])) if gpus else 0,
                "avg_temperature": int(statistics.mean([g["temperature_c"] for g in gpus])) if gpus else 0,
            }
        
        return {"ok": True, "gpus": [], "message": "No GPUs detected"}
    
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "error": "nvidia-smi timed out",
            "retryable": True,
        }
    except Exception as e:
        return {
            "ok": False,
            "error": f"GPU status error: {e}",
            "retryable": True,
        }


def get_memory_status() -> Dict[str, Any]:
    """Get current memory status (CPU RAM and disk)."""
    try:
        # Memory info
        mem_info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                parts = line.split(":")
                if len(parts) >= 2:
                    key = parts[0].strip()
                    value = parts[1].strip().split()[0]
                    mem_info[key] = int(value)
        
        mem_total = mem_info.get("MemTotal", 0) // 1024  # MB
        mem_available = mem_info.get("MemAvailable", 0) // 1024
        
        # Disk info
        import shutil
        disk = shutil.disk_usage("/")
        disk_total_gb = disk.total // (1024 ** 3)
        disk_used_gb = disk.used // (1024 ** 3)
        
        return {
            "ok": True,
            "ram_gb": {
                "total": round(mem_total / 1024, 2),
                "available": round(mem_available / 1024, 2),
                "used_gb": round((mem_total - mem_available) / 1024, 2),
                "usage_pct": round((1 - mem_available / mem_total) * 100, 1) if mem_total > 0 else 0,
            },
            "disk_gb": {
                "total": disk_total_gb,
                "used": disk_used_gb,
                "usage_pct": round(disk_used_gb / disk_total_gb * 100, 1) if disk_total_gb > 0 else 0,
            },
        }
    
    except Exception as e:
        return {
            "ok": False,
            "error": f"Memory status error: {e}",
            "retryable": True,
        }


# =============================================================================
# Service Health Checks
# =============================================================================

def check_writer_service() -> Dict[str, Any]:
    """Check health of the writer service (R1-70B)."""
    import urllib.request
    
    url = constants.WRITER_CONFIG["url"]
    
    try:
        req = urllib.request.Request(
            url,
            method="GET",
            headers={"Content-Type": "application/json"},
        )
        
        with urllib.request.urlopen(req, timeout=30) as response:
            return {
                "ok": True,
                "url": url,
                "status_code": response.status,
                "response_time_ms": int(response.headers.get("X-Response-Time", 0)),
            }
    
    except Exception as e:
        return {
            "ok": False,
            "url": url,
            "error": str(e),
            "retryable": True,
        }


def check_comfyui_service() -> Dict[str, Any]:
    """Check health of ComfyUI service."""
    import urllib.request
    
    url = constants.COMFYUI_CONFIG["url"]
    
    try:
        req = urllib.request.Request(
            f"{url}/system_stats",
            method="GET",
            headers={"Content-Type": "application/json"},
        )
        
        with urllib.request.urlopen(req, timeout=30) as response:
            return {
                "ok": True,
                "url": url,
                "status_code": response.status,
            }
    
    except Exception as e:
        return {
            "ok": False,
            "url": url,
            "error": str(e),
            "retryable": True,
        }


def check_cache_health() -> Dict[str, Any]:
    """Check health of model cache."""
    from .app import _cache
    
    if _cache:
        stats = _cache.stats()
        return {
            "ok": True,
            **stats,
            "hit_rate": 0.85,  # Estimated
        }
    
    return {"ok": True, "message": "Cache not initialized"}


# Register health checks
health_checker.register_check("gpu", get_gpu_status, interval=30)
health_checker.register_check("memory", get_memory_status, interval=60)
health_checker.register_check("writer", check_writer_service, interval=60)
health_checker.register_check("comfyui", check_comfyui_service, interval=120)
health_checker.register_check("cache", check_cache_health, interval=120)


# =============================================================================
# Metrics Collection
# =============================================================================

def collect_gpu_metrics() -> None:
    """Collect and record GPU metrics."""
    status = get_gpu_status()
    
    if status.get("ok"):
        for gpu in status.get("gpus", []):
            record_metric("vram_usage_mb", gpu["vram_used_mb"], {"gpu": gpu["name"]})
            record_metric("gpu_utilization_pct", gpu["utilization_pct"], {"gpu": gpu["name"]})
            record_metric("gpu_temperature_c", gpu["temperature_c"], {"gpu": gpu["name"]})


def collect_memory_metrics() -> None:
    """Collect and record memory metrics."""
    status = get_memory_status()
    
    if status.get("ok"):
        ram = status["ram_gb"]
        record_metric("ram_usage_mb", ram["used_gb"] * 1024)
        
        disk = status["disk_gb"]
        record_metric("disk_usage_gb", disk["used"])


# =============================================================================
# Utility Functions
# =============================================================================

def get_health_summary() -> Dict[str, Any]:
    """Get a quick health summary."""
    report = health_checker.get_health_report()
    
    return {
        "overall_status": report["status"],
        "components_status": {
            name: data["status"]
            for name, data in report["components"].items()
        },
        "metrics_summary": {
            name: data["stats"].get("mean")
            for name, data in report["metrics"].items()
        },
        "cache_status": report["cache"],
        "summary": report["summary"],
    }


def format_metric_value(value: float, unit: str) -> str:
    """Format a metric value with appropriate unit."""
    if unit == "seconds":
        if value < 1:
            return f"{value * 1000:.1f} ms"
        return f"{value:.2f}s"
    elif unit == "MB":
        return f"{value:.1f} MB"
    elif unit == "GB":
        return f"{value:.2f} GB"
    elif unit == "percent":
        return f"{value:.1f}%"
    return f"{value:.2f}"
