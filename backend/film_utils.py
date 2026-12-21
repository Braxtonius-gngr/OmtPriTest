"""
Film system utilities and batch rendering capabilities.
Provides enhanced film creation, batch rendering, and shot templates.
"""

import os
import json
import time
from typing import Dict, List, Optional, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

# Import MODELS
try:
    from .models import MODELS as MODELS_LIST
except ImportError:
    try:
        from models import MODELS as MODELS_LIST
    except ImportError:
        from models import MODELS_LIST

# Create MODEL_BY_ID if not present
try:
    from .models import MODEL_BY_ID
except ImportError:
    try:
        from .models import MODEL_BY_ID
    except ImportError:
        MODEL_BY_ID = {m["id"]: m for m in MODELS_LIST}

# Import constants
try:
    from . import constants
except ImportError:
    import constants as constants

# Import exceptions
try:
    from .exceptions import GenerationError, OMTError
except ImportError:
    from exceptions import GenerationError, OMTError


# =============================================================================
# Shot Templates
# =============================================================================

SHOT_TEMPLATES = {
    "portrait": {
        "prompt": "{subject}, {setting}, head and shoulders portrait",
        "motion": "subtle movement, gentle camera pan",
        "presets": ["showface", "zoomin"],
        "ref_mode": "edit",
        "defaults": {"steps": 30, "guidance": 5.0},
    },
    "action": {
        "prompt": "{subject} in dynamic pose, {setting}",
        "motion": "rapid movement, active camera tracking",
        "presets": ["zoomout", "showface"],
        "ref_mode": "edit",
        "defaults": {"steps": 30, "guidance": 6.0},
    },
    "closeup": {
        "prompt": "close-up on {subject}, {lighting}, detailed",
        "motion": "slow zoom, subtle expression changes",
        "presets": ["zoomin", "showface"],
        "ref_mode": "edit",
        "defaults": {"steps": 35, "guidance": 4.5},
    },
    "wide": {
        "prompt": "{subject} in environment, {setting}, wide shot",
        "motion": "panoramic movement, slow dolly out",
        "presets": ["zoomout", "showface"],
        "ref_mode": "edit",
        "defaults": {"steps": 25, "guidance": 5.5},
    },
    "dramatic": {
        "prompt": "dramatic {subject}, {lighting}, cinematic composition",
        "motion": "slow reveal, dramatic camera movement",
        "presets": ["zoomin", "showface"],
        "ref_mode": "edit",
        "defaults": {"steps": 40, "guidance": 7.0},
    },
    "intimate": {
        "prompt": "intimate {subject}, {lighting}, close personal moment",
        "motion": "gentle camera movement, subtle expressions",
        "presets": ["zoomin", "showface"],
        "ref_mode": "edit",
        "defaults": {"steps": 30, "guidance": 4.0},
    },
}


def get_template(template_name: str) -> Dict:
    """Get a shot template by name."""
    template = SHOT_TEMPLATES.get(template_name)
    if not template:
        raise ValueError(f"Unknown template: {template_name}")
    return template.copy()


def apply_template_to_shot(
    shot: Dict,
    template_name: str,
    replacements: Optional[Dict[str, str]] = None,
) -> Dict:
    """Apply a template to a shot with optional replacements."""
    template = get_template(template_name)
    shot["prompt"] = template["prompt"].format(**(replacements or {}))
    shot["motion"] = template["motion"].format(**(replacements or {}))
    shot["presets"] = template["presets"]
    shot["ref_mode"] = template["ref_mode"]
    shot["template"] = template_name
    return shot


# =============================================================================
# Batch Rendering System
# =============================================================================

@dataclass
class RenderJob:
    shot_index: int
    shot: Dict
    render_type: str  # "image" or "video"
    settings: Dict[str, Any]


class FilmBatchRenderer:
    """Batch renderer for film shots with parallel processing."""
    
    def __init__(
        self,
        max_workers: int = 4,
        progress_callback=None,
    ):
        self.max_workers = max_workers
        self.progress_callback = progress_callback
        self.results: List[Dict] = []
        self.errors: List[Dict] = []
    
    def render_shots(
        self,
        shots: List[Dict],
        shot_indices: Optional[List[int]] = None,
        render_type: str = "both",  # "image", "video", or "both"
        batch_size: int = 4,
    ) -> Dict[str, Any]:
        """Render multiple shots in parallel."""
        indices = shot_indices or list(range(len(shots)))
        jobs = []
        
        for i in indices:
            shot = shots[i]
            
            if render_type == "both":
                if shot.get("image"):
                    jobs.append(RenderJob(i, shot, "video", {}))
                else:
                    jobs.append(RenderJob(i, shot, "image", {}))
            elif render_type == "image":
                jobs.append(RenderJob(i, shot, "image", {}))
            elif render_type == "video":
                jobs.append(RenderJob(i, shot, "video", {}))
        
        self.results = []
        self.errors = []
        
        with ThreadPoolExecutor(max_workers=batch_size) as executor:
            futures = {
                executor.submit(self._render_single_job, job): job
                for job in jobs
            }
            
            for future in as_completed(futures):
                job = futures[future]
                try:
                    result = future.result()
                    self.results.append(result)
                    if self.progress_callback:
                        self.progress_callback("success", job.shot_index, result)
                except Exception as e:
                    error = {
                        "shot_index": job.shot_index,
                        "error": str(e),
                        "type": type(e).__name__,
                    }
                    self.errors.append(error)
                    if self.progress_callback:
                        self.progress_callback("error", job.shot_index, error)
        
        return {
            "total": len(jobs),
            "success": len(self.results),
            "failed": len(self.errors),
            "results": self.results,
            "errors": self.errors,
        }
    
    def _render_single_job(self, job: RenderJob) -> Dict:
        """Render a single shot."""
        start_time = time.time()
        
        try:
            if job.render_type == "image":
                result = self._render_image(job)
            else:
                result = self._render_video(job)
            
            result["render_time"] = round(time.time() - start_time, 2)
            result["shot_index"] = job.shot_index
            
            return result
        
        except Exception as e:
            raise GenerationError(
                generation_type=job.render_type,
                error=str(e),
                seed=job.shot.get("seed"),
            ) from e
    
    def _render_image(self, job: RenderJob) -> Dict:
        """Render a single image shot."""
        from .app import image as render_image, ImgReq
        
        shot = job.shot
        
        # Use model defaults if available
        model_id = shot.get("model_id", "qwen-omni-35")
        model = MODEL_BY_ID.get(model_id, {})
        defaults = model.get("defaults", {})
        
        req = ImgReq(
            repo_id=shot.get("repo_id", model.get("repo_id", "")),
            prompt=shot.get("prompt", ""),
            model_id=model_id,
            width=shot.get("width", defaults.get("width", 1024)),
            height=shot.get("height", defaults.get("height", 1024)),
            steps=shot.get("steps", defaults.get("steps", 30)),
            guidance=shot.get("guidance", defaults.get("guidance", 5.0)),
            seed=shot.get("seed", int(time.time())),
            dtype=shot.get("dtype", "bf16"),
            device=shot.get("device", "cuda"),
            reference_images=shot.get("reference_images", []),
            ref_mode=shot.get("ref_mode", "edit"),
        )
        
        result = render_image(req)
        
        if result.get("ok"):
            shot["image"] = result["image"]
            shot["seed"] = result.get("seed", shot.get("seed"))
        
        return result
    
    def _render_video(self, job: RenderJob) -> Dict:
        """Render a single video shot."""
        from .app import video as render_video, VidReq
        
        shot = job.shot
        
        if not shot.get("image"):
            return {"ok": False, "error": "No start frame for video"}
        
        # Use model defaults
        model_id = shot.get("model_id", "wan22-adult")
        model = MODEL_BY_ID.get(model_id, {})
        defaults = model.get("defaults", {})
        
        req = VidReq(
            repo_id=shot.get("repo_id", model.get("repo_id", "")),
            prompt=shot.get("motion", shot.get("prompt", "")),
            image=shot.get("image", ""),
            model_id=model_id,
            width=shot.get("width", defaults.get("width", 1024)),
            height=shot.get("height", defaults.get("height", 576)),
            num_frames=shot.get("num_frames", defaults.get("num_frames", 81)),
            fps=shot.get("fps", defaults.get("fps", 24)),
            steps=shot.get("steps", defaults.get("steps", 30)),
            guidance=shot.get("guidance", defaults.get("guidance", 5.0)),
            seed=shot.get("seed", int(time.time())),
            dtype=shot.get("dtype", "bf16"),
            device=shot.get("device", "cuda"),
        )
        
        result = render_video(req)
        
        if result.get("ok"):
            shot["video"] = result["video"]
            shot["seed"] = result.get("seed", shot.get("seed"))
        
        return result


# =============================================================================
# Film Timeline Generation
# =============================================================================

def generate_film_timeline(
    shots: List[Dict],
    cast_images: Optional[List[Dict]] = None,
) -> Dict[str, Any]:
    """Generate a comprehensive film timeline with shot metadata."""
    timeline = []
    
    for i, shot in enumerate(shots):
        shot_info = {
            "index": i,
            "prompt": shot.get("prompt", ""),
            "prompt_preview": shot.get("prompt", "")[:100] + "..." if len(shot.get("prompt", "")) > 100 else shot.get("prompt", ""),
            "motion": shot.get("motion", ""),
            "has_image": bool(shot.get("image")),
            "has_video": bool(shot.get("video")),
            "render_time": shot.get("render_time"),
            "presets": shot.get("presets", []),
            "template": shot.get("template"),
            "seed": shot.get("seed"),
            "model_id": shot.get("model_id"),
        }
        
        if cast_images and shot.get("reference_images"):
            shot_info["references"] = len(shot["reference_images"])
        
        timeline.append(shot_info)
    
    # Calculate summary statistics
    total_shots = len(timeline)
    completed = sum(1 for s in timeline if s["has_image"] or s["has_video"])
    avg_render_time = (
        sum(s["render_time"] or 0 for s in timeline) / total_shots
        if total_shots > 0
        else 0
    )
    
    return {
        "timeline": timeline,
        "total_shots": total_shots,
        "completed": completed,
        "pending": total_shots - completed,
        "avg_render_time": round(avg_render_time, 2),
        "cast_size": len(cast_images or []),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def save_film_timeline(
    timeline: Dict,
    output_dir: str = "out",
    filename: str = "film_timeline.json",
) -> str:
    """Save film timeline to JSON file."""
    os.makedirs(output_dir, exist_ok=True)
    path = os.path.join(output_dir, filename)
    
    with open(path, "w") as f:
        json.dump(timeline, f, indent=2)
    
    return path


def load_film_timeline(
    input_dir: str = "out",
    filename: str = "film_timeline.json",
) -> Optional[Dict]:
    """Load film timeline from JSON file."""
    path = os.path.join(input_dir, filename)
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return None


# =============================================================================
# Shot Preset Management
# =============================================================================

SHOT_PRESETS = {
    "framing": {
        "zoomin": {
            "label": "zoom in",
            "value": "in",
            "gen": "close-up, tight crop on the subject",
            "edit": "reframe the first picture closer on the subject, a tighter crop",
        },
        "zoomout": {
            "label": "zoom out",
            "value": "out",
            "gen": "wide shot, the whole body head to feet and more of the surroundings in frame",
            "edit": "reframe the first picture wider so the whole body and more of the surroundings are visible",
        },
    },
    "face": {
        "showface": {
            "label": "show face",
            "value": "show",
            "gen": "face clearly visible, looking toward the camera",
            "edit": "make the face clearly visible, looking toward the camera",
        },
        "hideface": {
            "label": "hide face",
            "value": "hide",
            "gen": "head turned away from the camera, face not visible",
            "edit": "turn the head away from the camera so the face is not visible, keep everything else the same",
        },
    },
    "clothing": {
        "nude": {
            "label": "nude",
            "value": "nude",
            "gen": "completely nude, no clothing",
            "edit": "make the person in the first picture completely nude, no clothing, same body and pose",
        },
    },
    "state": {
        "flaccid": {
            "label": "flaccid",
            "value": "flaccid",
            "gen": "nude, penis flaccid",
            "edit": "the man is nude, penis flaccid",
        },
        "erect": {
            "label": "erect",
            "value": "erect",
            "gen": "nude, penis erect",
            "edit": "the man is nude, penis erect",
        },
    },
}


def get_preset(slot: str, preset_id: str) -> Optional[Dict]:
    """Get a specific preset by slot and ID."""
    slot_presets = SHOT_PRESETS.get(slot)
    if slot_presets:
        return slot_presets.get(preset_id)
    return None


def get_all_presets(slot: Optional[str] = None) -> List[Dict]:
    """Get all presets, optionally filtered by slot."""
    presets = []
    
    for slot_name, slot_presets in SHOT_PRESETS.items():
        if slot is None or slot == slot_name:
            for preset_id, preset in slot_presets.items():
                preset = preset.copy()
                preset["slot"] = slot_name
                preset["id"] = preset_id
                presets.append(preset)
    
    return presets


def apply_preset_to_shot(shot: Dict, slot: str, preset_id: str) -> Dict:
    """Apply a preset to a shot, replacing any existing preset in the same slot."""
    preset = get_preset(slot, preset_id)
    if not preset:
        return shot
    
    # Remove existing preset in this slot if present
    existing_presets = shot.get("presets", [])
    presets_with_slot = [p for p in existing_presets if p.get("slot") != slot]
    
    # Add new preset
    shot["presets"] = presets_with_slot + [preset]
    
    # Update prompt with preset text
    if preset.get("gen"):
        shot["prompt"] = f"{preset['gen']}, {shot.get('prompt', '')}"
    
    return shot


# =============================================================================
# Utility Functions
# =============================================================================

def create_film_from_idea(
    idea: str,
    num_shots: int = 6,
    template: str = "cinematic",
    style: str = "cinematic",
    tone: str = "natural",
) -> List[Dict]:
    """Create a film from a simple idea using templates and styles."""
    shots = []
    
    for i in range(num_shots):
        shot = {
            "prompt": f"Shot {i+1}: {idea}",
            "motion": f"Motion for shot {i+1}",
            "template": template,
            "presets": ["showface", "zoomin"],
            "seed": 100 + i,
        }
        shots.append(shot)
    
    return shots


def optimize_shot_for_model(shot: Dict, model_id: str) -> Dict:
    """Optimize a shot's settings for a specific model."""
    model = MODEL_BY_ID.get(model_id, {})
    defaults = model.get("defaults", {})
    
    # Update shot with model defaults
    for key, value in defaults.items():
        if key not in shot:
            shot[key] = value
    
    # Set appropriate ref_mode based on model capabilities
    if model.get("ref_mode") == "edit" and not shot.get("ref_mode"):
        shot["ref_mode"] = "edit"
    
    return shot
