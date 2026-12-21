"""
Backend constants and configurations extracted from app.py and models.py.
This module provides centralized configuration management for the OMT backend.
"""

from typing import Literal

# =============================================================================
# Model Configuration Constants
# =============================================================================

# Model IDs in preferred loading order (for preloading)
PREFERRED_MODELS = [
    "qwen-omni-35",    # Qwen-Image 2.1 Omni (35-step)
    "wan22-adult",     # Wan 2.2 with adult LoRA
    "h3",              # MiniMax H3 (ComfyUI)
    "qwen-base",       # Qwen-Image official
    "kromoss",         # Kromoss MOSS-Image
]

# Model groups for organized loading
MODEL_GROUPS = {
    "t2i": ["qwen-omni-35", "qwen-base", "kromoss", "juggernaut-moss", "zimage-turbo", "zimage"],
    "i2v": ["wan22-adult", "wan22-rapid", "ltx2", "h3", "h3eros", "h3sulphur"],
}

# Default model parameters by kind
DEFAULTS_BY_KIND = {
    "t2i": {
        "steps": 30,
        "guidance": 4.0,
        "width": 1024,
        "height": 1024,
        "dtype": "bf16",
        "device": "cuda",
    },
    "i2v": {
        "steps": 30,
        "guidance": 5.0,
        "num_frames": 81,
        "fps": 16,
        "width": 1024,
        "height": 576,
        "dtype": "bf16",
        "device": "cuda",
    },
}

# =============================================================================
# Reference Image Configuration
# =============================================================================

# Reference image compression settings
REFERENCE_COMPRESSION = {
    "max_size": 1536,
    "quality": 85,
    "format": "JPEG",
    "resize_filter": "LANCZOS",
}

# Reference cache settings
REFERENCE_CACHE = {
    "max_size": 50,      # Maximum cached references
    "ttl_seconds": 600,  # Time-to-live: 10 minutes
}

# IP-Adapter and ControlNet defaults
REFERENCE_MODES = {
    "ipadapter": {
        "subfolder": "sdxl_models",
        "weight_name": "ip-adapter_sdxl_vit-h.safetensors",
        "image_encoder_folder": "models/image_encoder",
        "scale": 0.7,
    },
    "controlnet": {
        "default_scale": 0.8,
    },
}

# =============================================================================
# Preview Decoding Configuration
# =============================================================================

PREVIEW_CONFIG = {
    "default_interval": 1.0,      # Seconds between previews
    "early_stage_skip": 3,        # Skip every 3 previews in early stages
    "early_stage_threshold": 0.3, # First 30% is early stage
    "max_preview_size": 64,       # Max dimension for preview (for VRAM savings)
}

# =============================================================================
# Film System Configuration
# =============================================================================

FILM_SYSTEM = {
    "max_cast_size": 4,           # Maximum reference images in cast
    "default_shots": 6,
    "max_shots": 20,
}

# Shot templates for film creation
SHOT_TEMPLATES = {
    "portrait": {
        "prompt": "{subject}, {setting}, head and shoulders portrait",
        "motion": "subtle movement, gentle camera pan",
        "presets": ["showface", "zoomin"],
        "ref_mode": "edit",
    },
    "action": {
        "prompt": "{subject} in dynamic pose, {setting}",
        "motion": "rapid movement, active camera tracking",
        "presets": ["zoomout", "showface"],
        "ref_mode": "edit",
    },
    "closeup": {
        "prompt": "close-up on {subject}, {lighting}, detailed",
        "motion": "slow zoom, subtle expression changes",
        "presets": ["zoomin", "showface"],
        "ref_mode": "edit",
    },
    "wide": {
        "prompt": "{subject} in environment, {setting}, wide shot",
        "motion": "panoramic movement, slow dolly out",
        "presets": ["zoomout", "showface"],
        "ref_mode": "edit",
    },
}

# Script writer styles
WRITER_STYLES = {
    "cinematic": (
        "Film director style with shot composition, "
        "emphasizing visual storytelling and composition."
    ),
    "comic": (
        "Comic book style with panels, "
        "emphasizing bold visuals and clear action beats."
    ),
    "documentary": (
        "Natural, observational style, "
        "emphasizing authenticity and realism."
    ),
    "animated": (
        "Animated style with expressive movement, "
        "emphasizing fluid motion and clear emotions."
    ),
}

# =============================================================================
# Writer Service Configuration
# =============================================================================

WRITER_CONFIG = {
    "url": "https://deepseek.tail34760a.ts.net/v1/chat/completions",
    "model": "r1-70b",
    "max_tokens": 2000,
    "timeout_seconds": 300,
}

# =============================================================================
# ComfyUI Configuration
# =============================================================================

COMFYUI_CONFIG = {
    "url": "https://comfy.tail34760a.ts.net",
    "turbo_lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    "default_fps": 24,
}

# =============================================================================
# GPU Configuration
# =============================================================================

GPU_CONFIG = {
    "max_vram_gb": 48,
    "batch_size": 4,
    "preview_interval": 1.0,
    "default_dtype": "bf16",
    "enable_fp8": True,
}

# GPU memory thresholds for smart eviction
GPU_MEMORY_THRESHOLDS = {
    "evict_when_used_pct": 80,   # Evict if VRAM > 80% used
    "keep_threshold_mb": 2048,   # Keep models using < 2GB
}

# =============================================================================
# Performance Metrics Configuration
# =============================================================================

METRICS_CONFIG = {
    "max_samples": 100,           # Keep last 100 samples per metric
    "track": [
        "model_load_times",
        "generation_times",
        "reference_processing_times",
        "preview_decode_times",
        "total_generation_times",
    ],
}

# =============================================================================
# Optimization Flags
# =============================================================================

OPTIMIZATION_FLAGS = {
    "enable_cache_eviction": True,
    "enable_concurrent_loading": True,
    "enable_batch_rendering": True,
    "enable_adaptive_preview": True,
    "enable_reference_caching": True,
    "enable_model_preloading": True,
}

# =============================================================================
# Error Handling Configuration
# =============================================================================

ERROR_HANDLING = {
    "max_retries": 3,
    "retry_delay_min": 1,          # seconds
    "retry_delay_max": 10,         # seconds
    "retry_multiplier": 2,
    "retry_exceptions": [
        "ConnectionError",
        "TimeoutError",
        "GPUOutOfMemoryError",
        "RemoteServiceUnavailable",
    ],
}

# =============================================================================
# Health Check Configuration
# =============================================================================

HEALTH_CHECK = {
    "gpu_check_interval": 30,      # seconds between GPU checks
    "writer_check_interval": 60,   # seconds between writer checks
    "cache_check_interval": 120,   # seconds between cache checks
}

# =============================================================================
# File and Directory Paths
# =============================================================================

PATHS = {
    "out_dir": "out",
    "logs_dir": "logs",
    "frontend_dir": "frontend",
    "hf_hub_cache": None,  # Defaults to standard HuggingFace cache
}

# =============================================================================
# API Response Constants
# =============================================================================

API_RESPONSES = {
    "success": {"status": "success", "code": 200},
    "created": {"status": "created", "code": 201},
    "accepted": {"status": "accepted", "code": 202},
    "error": {"status": "error", "code": 500},
    "unavailable": {"status": "unavailable", "code": 503},
}

# =============================================================================
# Logging Configuration
# =============================================================================

LOGGING = {
    "level": "INFO",
    "format": "[%(asctime)s] %(levelname)s: %(message)s",
    "max_file_size_mb": 100,
    "backup_count": 5,
}

# =============================================================================
# Utility Functions
# =============================================================================


def get_model_defaults(model_id: str) -> dict:
    """Get default parameters for a model by ID."""
    from .models import MODELS, MODEL_BY_ID
    
    model = MODEL_BY_ID.get(model_id)
    if not model:
        return {}
    
    kind = model.get("kind", "t2i")
    defaults = DEFAULTS_BY_KIND.get(kind, DEFAULTS_BY_KIND["t2i"]).copy()
    
    # Add model-specific defaults if available
    if model.get("defaults"):
        defaults.update(model["defaults"])
    
    return defaults


def get_reference_mode_config(mode: str) -> dict:
    """Get configuration for a reference image mode."""
    if mode == "ipadapter":
        return REFERENCE_MODES["ipadapter"].copy()
    elif mode == "controlnet":
        return REFERENCE_MODES["controlnet"].copy()
    elif mode == "edit":
        return {"ref_mode": "edit"}
    return {"ref_mode": mode}


def should_preload_model(model_id: str) -> bool:
    """Check if a model should be preloaded on startup."""
    return model_id in PREFERRED_MODELS


def get_model_group(model_id: str) -> str:
    """Get the group (t2i or i2v) for a model."""
    for group, models in MODEL_GROUPS.items():
        if model_id in models:
            return group
    return "t2i"  # Default
