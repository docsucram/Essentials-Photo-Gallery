"""
Offline Smart "Best Shots / Highlights" Scoring & Diversity Selection Engine (v2).

Pure-Python, strictly Qt-free and ``cv2``-free two-stage photography-aware funnel:
- **Stage 1:** Instant catalog metadata scoring (dominant user signals, high-ISO
  noise attenuation, shallow-DOF bokeh protection, conditional slow-shutter risk,
  pre-cached ``face_sharpness``, and optional zero-download CLIP-IQA aesthetic boost).
- **Stage 2:** Cloud-safe targeted deep check on the bounded shortlist + immediate
  burst siblings (thumbnail WebP exposure/dynamic-range balance, scale-invariant
  eye-band face-region focus via Pillow/NumPy with persistent ``media_signatures``
  caching, and head-to-head rapid burst winner selection).
"""

from __future__ import annotations

import base64
import heapq
import datetime
import io
import os
import random
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from src.core.screenshot_detector import screenshot_doc_sql_clause
from src.utils.paths import is_cloud_only_stat
from src.utils.runtime_helpers import safe_fromtimestamp

_PG64_MAGIC = b"PG64THMB"
_RAW_EXTS: frozenset[str] = frozenset(
    {
        ".dng", ".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2",
        ".orf", ".ori", ".rw2", ".rwl", ".pef", ".raf", ".srw", ".3fr", ".iiq",
        ".kdc", ".mrw", ".x3f", ".gpr", ".tif", ".tiff",
    }
)
_EXPOSURE_FRAC_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*")
_EXPOSURE_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*")

_AESTHETIC_POS_PROMPTS: tuple[str, ...] = (
    "a sharp, tack-focused, well-composed photograph with natural lighting",
    "a vivid, crisp, high-quality professional photo with balanced exposure",
    "a clean, expressive, aesthetically pleasing photograph",
)
_AESTHETIC_NEG_PROMPTS: tuple[str, ...] = (
    "a blurry, out-of-focus, motion-blurred photograph",
    "a cluttered accidental snapshot or messy low-quality picture",
    "a dark muddy underexposed or blown-out overexposed photo",
    "a utilitarian reference photo of a power outlet, cable, appliance label, plumbing, tape measure, or product packaging",
    "a photo of a computer monitor, TV screen, phone screen, receipt, or printed paperwork",
)

FACE_SHARP_THRESHOLD = 18.0
FACE_SOFT_THRESHOLD = 8.0


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    """Scored media candidate used for burst deduplication and bucketed selection."""

    media_id: int
    score: float
    sharpness: float
    ts: float | None
    local_dt: datetime.datetime | None
    dhash: int | None = None
    is_video: bool = False
    user_tier: int = 0
    face_sharpness: float | None = None
    motion_risk_penalty: float = 0.0
    mtime: int = 0
    file_path: str = ""
    stack_parent_id: int | None = None


def normalize_ts_seconds(raw_ts: int | float | None) -> float | None:
    """Normalize a Unix timestamp (seconds or milliseconds) to float seconds."""
    if raw_ts is None:
        return None
    val = float(raw_ts)
    if val <= 0.0:
        return None
    if val > 100_000_000_000.0:
        val /= 1000.0
    return val


def ts_to_local_dt(raw_ts: int | float | None) -> datetime.datetime | None:
    """Convert a Unix timestamp (seconds or milliseconds) to local datetime."""
    sec = normalize_ts_seconds(raw_ts)
    if sec is None:
        return None
    return safe_fromtimestamp(sec)


def iter_chunks(seq: Sequence[int], size: int = 900):
    """Yield bounded chunks for SQLite IN (...) parameter lists."""
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


def resolve_best_shots_limit(limit_mode: str | int, pool_size: int) -> int:
    """Resolve ``limit_mode`` ('top_15', 'top_20', 'top_30', 'top_10_pct', or int) to a count."""
    if pool_size <= 0:
        return 0
    if isinstance(limit_mode, int) and not isinstance(limit_mode, bool):
        return max(0, limit_mode)
    mode = str(limit_mode or "top_20").strip().lower()
    if mode == "top_15":
        return 15
    if mode == "top_20":
        return 20
    if mode == "top_30":
        return 30
    if mode == "top_10_pct":
        return max(10, min(150, round(0.10 * pool_size)))
    if mode.isdigit():
        return max(0, int(mode))
    return 20


def _read_val(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    try:
        return row[key]
    except (KeyError, IndexError, TypeError):
        return getattr(row, key, default)


def _parse_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if val == val else None


def parse_exposure_time(raw: Any) -> float | None:
    """Parse EXIF exposure_time ('1/30', '1/250 s', float, int) into positive seconds."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val > 0.0 and val == val else None
    text = str(raw).strip()
    if not text:
        return None
    m_frac = _EXPOSURE_FRAC_RE.match(text)
    if m_frac:
        num = float(m_frac.group(1))
        den = float(m_frac.group(2))
        if den > 0.0 and num > 0.0:
            return num / den
        return None
    m_num = _EXPOSURE_NUM_RE.match(text)
    if m_num:
        val = float(m_num.group(1))
        return val if val > 0.0 else None
    return None


def _iso_sharpness_factor(iso: float | None) -> float:
    """Attenuate whole-frame Laplacian credit above ISO 1600 to discount sensor grain."""
    if iso is None or iso <= 1600.0:
        return 1.0
    if iso >= 12800.0:
        return 0.35
    t = (iso - 1600.0) / (12800.0 - 1600.0)
    return 1.0 - 0.65 * t


def _face_focus_delta(face_sharpness: float) -> float:
    """Map scale-invariant upper-face focus energy to a bounded score delta."""
    fs = float(face_sharpness)
    if fs >= FACE_SHARP_THRESHOLD:
        t = min(1.0, (fs - FACE_SHARP_THRESHOLD) / 27.0)
        return 6.0 + 8.0 * t
    if fs <= FACE_SOFT_THRESHOLD:
        t = min(1.0, max(0.0, (FACE_SOFT_THRESHOLD - fs) / 6.0))
        return -8.0 - 6.0 * t
    return 0.0


def _compute_user_tier(is_fav: bool, rating: int, flag: int) -> int:
    """
    Compute monotonic tier strictly for top user highlights (Favourite, 5★).
    4★, 3★, and Pick (flag == 1) contribute additive score bonuses rather than hard tier walls.
    """
    if is_fav:
        return 1000 + (max(0, rating) * 100)
    if rating >= 5:
        return 500
    return 0


def score_media_rows(
    rows: Sequence[Any],
    sharpness_by_id: Mapping[int, float],
    people_media_ids: set[int] | frozenset[int],
    dhash_by_id: Mapping[int, int] | None = None,
    *,
    normalize_sharpness: bool = True,
    face_area_by_id: Mapping[int, float] | None = None,
    face_sharpness_by_id: Mapping[int, float] | None = None,
    aesthetic_boost_by_id: Mapping[int, float] | None = None,
    exposure_delta_by_id: Mapping[int, float] | None = None,
) -> list[ScoredCandidate]:
    """
    Compute photography-aware Stage 1 quality scores for pre-fetched media rows.

    Explicit user signals (favourite, rating, picked flag) stay strictly dominant.
    Whole-frame sharpness is gently adjusted for high-ISO grain, shallow-DOF bokeh
    portraits, conditional slow-shutter motion risk, cached face-region sharpness,
    optional CLIP-IQA aesthetic boost, and optional thumbnail exposure delta.
    """
    if not rows:
        return []

    first_row = rows[0]
    if isinstance(first_row, Mapping):
        def _get(r: Any, k: str, default: Any = None) -> Any:
            return r.get(k, default)
    elif hasattr(first_row, "keys"):
        _avail_keys = frozenset(first_row.keys())
        def _get(r: Any, k: str, default: Any = None) -> Any:
            return r[k] if k in _avail_keys else default
    else:
        _get = _read_val

    raw_sharpness: list[float] = []
    row_ids: list[int] = []
    for row in rows:
        mid = int(_get(row, "id"))
        row_ids.append(mid)
        sh_raw = sharpness_by_id.get(mid)
        raw_sharpness.append(float(sh_raw) if sh_raw and sh_raw > 0.0 else 0.0)

    pos_sharpness = sorted(v for v in raw_sharpness if v > 0.0)
    if len(pos_sharpness) >= 5:
        p95_idx = min(len(pos_sharpness) - 1, int(0.95 * (len(pos_sharpness) - 1)))
        ref_sh = pos_sharpness[p95_idx]
    elif pos_sharpness:
        ref_sh = pos_sharpness[-1]
    else:
        ref_sh = 0.0

    has_fa_map = face_area_by_id is not None
    has_fs_map = face_sharpness_by_id is not None
    has_aes_map = aesthetic_boost_by_id is not None
    has_exp_map = exposure_delta_by_id is not None
    has_dh_map = dhash_by_id is not None
    _join = os.path.join

    candidates: list[ScoredCandidate] = []
    for row, mid, sh in zip(rows, row_ids, raw_sharpness):
        is_fav = bool(_get(row, "is_favourite", 0))
        rating_raw = _get(row, "rating", 0)
        rating = int(rating_raw) if rating_raw and rating_raw > 0 else 0
        flag = int(_get(row, "flag", 0) or 0)
        has_people = mid in people_media_ids
        lat = _get(row, "lat")
        lon = _get(row, "lon")
        if lat is not None and lon is not None:
            has_place = True
        else:
            city_raw = _get(row, "city")
            country_raw = _get(row, "country")
            has_place = bool(
                (city_raw and str(city_raw).strip())
                or (country_raw and str(country_raw).strip())
            )
        cap_raw = _get(row, "caption")
        has_caption = bool(cap_raw and str(cap_raw).strip())
        is_edited = _get(row, "edited_at") is not None
        cam_raw = _get(row, "camera_model")
        has_camera = bool(cam_raw and str(cam_raw).strip())
        is_video = bool(_get(row, "is_video", 0))
        user_tier = _compute_user_tier(is_fav, rating, flag)

        if normalize_sharpness:
            if ref_sh > 0.0 and sh > 0.0:
                sh_pts = (sh / ref_sh) * 20.0
                if sh_pts > 20.0:
                    sh_pts = 20.0
            else:
                sh_pts = 0.0
        else:
            sh_pts = sh * 0.05
            if sh_pts > 20.0:
                sh_pts = 20.0

        # High-ISO noise attenuation
        iso = _parse_float(_get(row, "iso"))
        iso_factor = _iso_sharpness_factor(iso)
        sh_pts *= iso_factor
        iso_noise_penalty = (
            -4.0
            if (iso is not None and iso >= 12800.0 and user_tier == 0)
            else 0.0
        )

        # Guarded shallow-DOF bokeh protection:
        # Requires actual signature sharpness > 0 and non-ultrashort lens focal length
        # so un-indexed shots and smartphone hyperfocal f/1.7 frames do not get a free boost.
        max_face_area = (
            float(face_area_by_id.get(mid, 0.0) or 0.0)
            if has_fa_map
            else float(_get(row, "max_face_area", 0.0) or 0.0)
        )
        f_number = _parse_float(_get(row, "f_number"))
        actual_focal = _parse_float(_get(row, "focal_length"))
        is_real_bokeh_lens = actual_focal is None or actual_focal >= 15.0
        if (
            sh > 0.0
            and max_face_area >= 0.015
            and f_number is not None
            and 0.0 < f_number <= 2.8
            and is_real_bokeh_lens
        ):
            if sh_pts < 12.5:
                sh_pts = 12.5

        # Conditional slow-shutter risk (waived later if face_sharpness proves sharp)
        exp_s = parse_exposure_time(_get(row, "exposure_time"))
        focal_35 = (
            _parse_float(_get(row, "focal_length_35mm"))
            or actual_focal
            or 50.0
        )
        has_face_box = has_people or max_face_area >= 0.0025
        motion_risk_penalty = 0.0
        if has_face_box and exp_s is not None:
            min_safe_shutter = max(1.0 / 60.0, 1.0 / max(60.0, focal_35))
            if exp_s > min_safe_shutter:
                ratio = exp_s / (1.0 / 60.0)
                t = min(1.0, max(0.0, (ratio - 1.0) / 3.0))
                motion_risk_penalty = -(3.0 + 3.0 * t)

        # Cached face-region sharpness delta
        cached_fs: float | None = None
        face_delta = 0.0
        if has_fs_map:
            fs_val = face_sharpness_by_id.get(mid)
            if fs_val is not None:
                cached_fs = float(fs_val)
                face_delta = _face_focus_delta(cached_fs)
                if cached_fs >= FACE_SHARP_THRESHOLD:
                    motion_risk_penalty = 0.0

        aesthetic_boost = (
            float(aesthetic_boost_by_id.get(mid, 0.0) or 0.0)
            if has_aes_map
            else 0.0
        )
        exposure_delta = (
            float(exposure_delta_by_id.get(mid, 0.0) or 0.0)
            if has_exp_map
            else 0.0
        )

        if rating == 4:
            rating_pts = 22.0
        elif rating == 3:
            rating_pts = 12.0
        else:
            rating_pts = float(rating) * 12.0
        score = (
            (40.0 if is_fav else 0.0)
            + rating_pts
            + (14.0 if flag == 1 else 0.0)
            + sh_pts
            + iso_noise_penalty
            + motion_risk_penalty
            + face_delta
            + aesthetic_boost
            + exposure_delta
            + (10.0 if has_people else 0.0)
            + (6.0 if has_place else 0.0)
            + (5.0 if has_caption else 0.0)
            + (6.0 if is_edited else 0.0)
            + (4.0 if has_camera else 0.0)
        )

        local_dt = _get(row, "local_dt")
        eff_ts = (
            normalize_ts_seconds(_get(row, "date_taken"))
            or normalize_ts_seconds(_get(row, "eff_dt"))
            or normalize_ts_seconds(_get(row, "mtime"))
        )
        if local_dt is None and eff_ts is not None:
            local_dt = safe_fromtimestamp(eff_ts)

        file_path_raw = _get(row, "file_path")
        if file_path_raw:
            file_path = str(file_path_raw)
        else:
            fpath = _get(row, "folder_path")
            fname = _get(row, "filename")
            file_path = _join(str(fpath), str(fname)) if (fpath and fname) else ""

        raw_stack = _get(row, "stack_parent_id")
        stack_parent_id = int(raw_stack) if raw_stack is not None else None
        mtime_val = int(_get(row, "mtime", 0) or 0)

        dhash = dhash_by_id.get(mid) if has_dh_map else None
        candidates.append(
            ScoredCandidate(
                media_id=mid,
                score=float(score),
                sharpness=float(sh),
                ts=eff_ts,
                local_dt=local_dt,
                dhash=dhash,
                is_video=is_video,
                user_tier=user_tier,
                face_sharpness=cached_fs,
                motion_risk_penalty=float(motion_risk_penalty),
                mtime=mtime_val,
                file_path=file_path,
                stack_parent_id=stack_parent_id,
            )
        )
    return candidates


def _read_semantic_meta(semantic_repo: Any, key: str) -> str | None:
    if hasattr(semantic_repo, "get_meta"):
        val = semantic_repo.get_meta(key)
        return str(val) if val is not None else None
    try:
        conn = semantic_repo._conn()
        row = conn.execute(
            "SELECT value FROM semantic_meta WHERE key = ?;",
            (key,),
        ).fetchone()
        return str(row[0]) if row and row[0] is not None else None
    except Exception:
        return None


def _write_semantic_meta(semantic_repo: Any, key: str, value: str) -> None:
    if hasattr(semantic_repo, "set_meta"):
        semantic_repo.set_meta(key, value)
        return
    try:
        lock = getattr(semantic_repo, "_lock", None)
        if lock is not None:
            with lock:
                conn = semantic_repo._conn()
                conn.execute(
                    "INSERT OR REPLACE INTO semantic_meta(key, value) VALUES (?, ?);",
                    (key, value),
                )
                conn.commit()
        else:
            conn = semantic_repo._conn()
            conn.execute(
                "INSERT OR REPLACE INTO semantic_meta(key, value) VALUES (?, ?);",
                (key, value),
            )
            conn.commit()
    except Exception:
        pass


def compute_clip_aesthetic_scores(
    semantic_repo: Any,
    media_ids: Sequence[int],
    *,
    allow_text_encode: bool = True,
    cancel_cb: Callable[[], bool] | None = None,
) -> dict[int, float]:
    """
    Compute bounded CLIP-IQA aesthetic score boosts (``-14.0 .. +20.0``) from
    existing ``semantic_vectors.db`` embeddings without downloading models.

    Returns ``{}`` immediately when ``semantic_repo`` is missing, its database
    file does not exist, or no vectors are indexed. Cached positive/negative
    prompt ensemble vectors live in ``semantic_meta`` so repeat runs require
    zero ONNX inference.
    """
    if semantic_repo is None or not media_ids:
        return {}
    if cancel_cb is not None and cancel_cb():
        return {}

    db_path = getattr(semantic_repo, "db_path", None)
    if db_path is not None and str(db_path) != ":memory:":
        try:
            if not Path(db_path).is_file():
                return {}
        except OSError:
            return {}

    try:
        import numpy as np

        mat_ids, mat_vecs = semantic_repo.load_matrix()
        if mat_ids is None or mat_vecs is None or mat_ids.size == 0:
            return {}

        model_id = "default"
        if hasattr(semantic_repo, "get_stored_model_id"):
            stored = semantic_repo.get_stored_model_id()
            if stored:
                model_id = str(stored).strip().lower()

        pos_key = f"aesthetic_pos_v3_{model_id}"
        neg_key = f"aesthetic_neg_v3_{model_id}"
        pos_b64 = _read_semantic_meta(semantic_repo, pos_key)
        neg_b64 = _read_semantic_meta(semantic_repo, neg_key)

        pos_vec: np.ndarray | None = None
        neg_vec: np.ndarray | None = None
        dim = int(mat_vecs.shape[1])

        def _decode_b64_fp16(b64_str: str | None) -> np.ndarray | None:
            if not b64_str:
                return None
            try:
                raw = base64.b64decode(b64_str)
                vec = np.frombuffer(raw, dtype=np.float16).astype(np.float32)
                if vec.shape[0] != dim:
                    return None
                norm = float(np.linalg.norm(vec))
                return (vec / norm) if norm > 1e-8 else None
            except Exception:
                return None

        pos_vec = _decode_b64_fp16(pos_b64)
        neg_vec = _decode_b64_fp16(neg_b64)

        if (pos_vec is None or neg_vec is None) and allow_text_encode:
            if cancel_cb is not None and cancel_cb():
                return {}
            try:
                from src.core.semantic_engine import SemanticEngine

                eng = SemanticEngine()
                eng_mid = eng.active_model_id() if hasattr(eng, "active_model_id") else None
                models_match = (
                    not eng_mid
                    or model_id == "default"
                    or str(eng_mid).strip().lower() == model_id
                )
                if eng.is_available() and models_match:
                    if pos_vec is None:
                        p_parts = [
                            v for p in _AESTHETIC_POS_PROMPTS
                            if (v := eng.encode_text_ensemble(p)) is not None
                        ]
                        if p_parts:
                            avg_p = np.mean(np.stack(p_parts, axis=0), axis=0).astype(np.float32)
                            n_p = float(np.linalg.norm(avg_p))
                            if n_p > 1e-8:
                                pos_vec = avg_p / n_p
                                _write_semantic_meta(
                                    semantic_repo,
                                    pos_key,
                                    base64.b64encode(pos_vec.astype(np.float16).tobytes()).decode("ascii"),
                                )
                    if neg_vec is None:
                        n_parts = [
                            v for p in _AESTHETIC_NEG_PROMPTS
                            if (v := eng.encode_text_ensemble(p)) is not None
                        ]
                        if n_parts:
                            avg_n = np.mean(np.stack(n_parts, axis=0), axis=0).astype(np.float32)
                            n_n = float(np.linalg.norm(avg_n))
                            if n_n > 1e-8:
                                neg_vec = avg_n / n_n
                                _write_semantic_meta(
                                    semantic_repo,
                                    neg_key,
                                    base64.b64encode(neg_vec.astype(np.float16).tobytes()).decode("ascii"),
                                )
            except Exception:
                return {}

        if pos_vec is None or neg_vec is None:
            return {}
        if cancel_cb is not None and cancel_cb():
            return {}

        target_set = {int(mid) for mid in media_ids}
        mask = np.fromiter(
            (int(mid) in target_set for mid in mat_ids),
            dtype=bool,
            count=int(mat_ids.size),
        )
        if not np.any(mask):
            return {}

        sub_ids = mat_ids[mask]
        sub_mat = mat_vecs[mask].astype(np.float32, copy=False)
        raw_diff = (sub_mat @ pos_vec) - (sub_mat @ neg_vec)

        std = float(np.std(raw_diff))
        if std <= 1e-6:
            return {int(mid): 0.0 for mid in sub_ids}

        mean = float(np.mean(raw_diff))
        z = np.clip((raw_diff - mean) / (2.0 * std), -1.0, 1.0)
        out: dict[int, float] = {}
        for mid, zval in zip(sub_ids, z):
            zv = float(zval)
            out[int(mid)] = zv * 20.0 if zv >= 0.0 else zv * 14.0
        return out
    except Exception:
        return {}


def compute_thumbnail_exposure_delta(webp_blob: bytes | None) -> float:
    """
    Evaluate exposure & dynamic-range balance from a cached ``thumbnails.db``
    WebP blob (stripping the optional ``PG64THMB`` prefix).
    """
    if not webp_blob:
        return 0.0
    try:
        import numpy as np
        from PIL import Image

        raw = webp_blob[8:] if webp_blob.startswith(_PG64_MAGIC) else webp_blob
        with Image.open(io.BytesIO(raw)) as img:
            rgb = img.convert("RGB")
            arr = np.asarray(rgb, dtype=np.float32)
        if arr.size == 0:
            return 0.0
        luma = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        clipped_white = float(np.mean(luma >= 250.0))
        crushed_black = float(np.mean(luma <= 6.0))
        p05, p95 = np.percentile(luma, [5.0, 95.0])
        dyn_range = float(p95 - p05)

        if clipped_white > 0.28 and dyn_range < 140.0:
            t = min(1.0, (clipped_white - 0.28) / 0.40)
            return -(8.0 + 6.0 * t)
        if crushed_black > 0.50 and float(p95) < 110.0:
            t = min(1.0, (crushed_black - 0.50) / 0.35)
            return -(8.0 + 6.0 * t)
        if dyn_range >= 140.0 and clipped_white <= 0.12 and crushed_black <= 0.25:
            t = min(1.0, (dyn_range - 140.0) / 80.0)
            return 2.0 + 2.0 * t
        return 0.0
    except Exception:
        return 0.0


def _open_local_image_for_focus(file_path: str | Path) -> Any | None:
    """Open a local readable image efficiently at <= 1600 px long edge (no rawpy/cv2)."""
    from PIL import Image, ImageOps

    p = Path(file_path)
    ext = p.suffix.lower()
    if ext in _RAW_EXTS:
        try:
            from src.imaging.raw_fast_thumb import extract_tiff_embedded_jpeg

            extracted = extract_tiff_embedded_jpeg(p, target_size=1600)
            if extracted is None:
                return None
            jpeg_bytes, orient = extracted
            img = Image.open(io.BytesIO(jpeg_bytes))
            img.load()
            if orient == 3:
                img = img.rotate(180, expand=True)
            elif orient == 6:
                img = img.rotate(-90, expand=True)
            elif orient == 8:
                img = img.rotate(90, expand=True)
            if max(img.size) > 1600:
                img.thumbnail((1600, 1600), Image.Resampling.BILINEAR)
            return img
        except Exception:
            return None

    img = Image.open(p)
    try:
        img.draft("RGB", (1600, 1600))
    except Exception:
        pass
    img = ImageOps.exif_transpose(img)
    if max(img.size) > 1600:
        img.thumbnail((1600, 1600), Image.Resampling.BILINEAR)
    return img


def compute_face_region_sharpness(
    file_path: str | Path | None,
    face_boxes: Sequence[tuple[float, float, float, float]],
    *,
    fallback_thumb_bytes: bytes | None = None,
) -> float | None:
    """
    Compute scale-invariant upper-face / eye-band focus energy in pure Pillow + NumPy.

    Strictly guards disk access with ``is_cloud_only_stat()`` so OneDrive placeholders
    are never hydrated; falls back to ``fallback_thumb_bytes`` when cloud-only or absent.
    """
    valid_boxes = [
        (float(x), float(y), float(w), float(h))
        for x, y, w, h in face_boxes
        if float(w) > 0.0 and float(h) > 0.0 and (float(w) * float(h)) >= 0.0025
    ]
    if not valid_boxes:
        return None
    valid_boxes.sort(key=lambda b: b[2] * b[3], reverse=True)
    top_boxes = valid_boxes[:2]

    try:
        import numpy as np
        from PIL import Image

        img = None
        if file_path:
            p = Path(file_path)
            try:
                st = os.stat(p, follow_symlinks=False)
            except OSError:
                st = None
            if st is not None and not is_cloud_only_stat(st):
                try:
                    img = _open_local_image_for_focus(p)
                except Exception:
                    img = None

        if img is None and fallback_thumb_bytes:
            raw = (
                fallback_thumb_bytes[8:]
                if fallback_thumb_bytes.startswith(_PG64_MAGIC)
                else fallback_thumb_bytes
            )
            try:
                img = Image.open(io.BytesIO(raw))
                img.load()
            except Exception:
                img = None

        if img is None:
            return None

        try:
            gray_img = img.convert("L")
            img_w, img_h = gray_img.size
            if img_w < 8 or img_h < 8:
                return None

            scores: list[float] = []
            for rx, ry, rw, rh in top_boxes:
                # Upper-face / eye band crop
                x0 = max(0, min(img_w - 1, int((rx + 0.10 * rw) * img_w)))
                x1 = max(x0 + 1, min(img_w, int((rx + 0.90 * rw) * img_w)))
                y0 = max(0, min(img_h - 1, int((ry + 0.12 * rh) * img_h)))
                y1 = max(y0 + 1, min(img_h, int((ry + 0.62 * rh) * img_h)))
                if (x1 - x0) < 4 or (y1 - y0) < 4:
                    continue
                patch = gray_img.crop((x0, y0, x1, y1)).resize(
                    (128, 128), Image.Resampling.BILINEAR
                )
                arr = np.asarray(patch, dtype=np.float32)
                # 3x3 Sobel + Laplacian focus energy
                p_pad = np.pad(arr, 1, mode="edge")
                gx = (
                    p_pad[:-2, 2:] + 2.0 * p_pad[1:-1, 2:] + p_pad[2:, 2:]
                    - p_pad[:-2, :-2] - 2.0 * p_pad[1:-1, :-2] - p_pad[2:, :-2]
                )
                gy = (
                    p_pad[2:, :-2] + 2.0 * p_pad[2:, 1:-1] + p_pad[2:, 2:]
                    - p_pad[:-2, :-2] - 2.0 * p_pad[:-2, 1:-1] - p_pad[:-2, 2:]
                )
                sobel_mag = float(np.mean(np.hypot(gx, gy)))
                lap = (
                    p_pad[:-2, 1:-1] + p_pad[2:, 1:-1]
                    + p_pad[1:-1, :-2] + p_pad[1:-1, 2:]
                    - 4.0 * p_pad[1:-1, 1:-1]
                )
                lap_std = float(np.std(lap))
                scores.append(float(np.hypot(sobel_mag * 0.5, lap_std)))
            return max(scores) if scores else None
        finally:
            try:
                img.close()
            except Exception:
                pass
    except Exception:
        return None


def _are_rapid_burst_siblings(
    a: ScoredCandidate,
    b: ScoredCandidate,
    *,
    burst_window_sec: float = 5.0,
    dhash_hamming_thresh: int = 12,
) -> bool:
    if a.stack_parent_id is not None and a.stack_parent_id == b.stack_parent_id:
        return True
    if a.ts is None or b.ts is None:
        return False
    if abs(a.ts - b.ts) > burst_window_sec:
        return False
    if a.dhash is not None and b.dhash is not None:
        return (a.dhash ^ b.dhash).bit_count() <= dhash_hamming_thresh
    return False


def _pick_burst_winners_head_to_head(
    candidates: list[ScoredCandidate],
    *,
    burst_window_sec: float = 5.0,
    dhash_hamming_thresh: int = 12,
) -> list[ScoredCandidate]:
    """
    Cluster rapid bursts (``abs(dt) <= 5 s`` and ``dhash64`` Hamming ``<= 12``,
    or shared ``stack_parent_id``) and keep strictly the single best frame per
    burst ranked by user tier first, then combined v2 score.
    """
    if len(candidates) <= 1:
        return list(candidates)

    ordered = sorted(
        candidates,
        key=lambda c: (
            -c.user_tier,
            -c.score,
            -(c.face_sharpness if c.face_sharpness is not None else -1.0),
            -c.sharpness,
            c.media_id,
        ),
    )
    winners: list[ScoredCandidate] = []
    for cand in ordered:
        is_sibling = False
        for w in winners:
            if _are_rapid_burst_siblings(
                cand,
                w,
                burst_window_sec=burst_window_sec,
                dhash_hamming_thresh=dhash_hamming_thresh,
            ):
                is_sibling = True
                break
        if not is_sibling:
            winners.append(cand)
    return winners


def refine_shortlist_stage2(
    candidates: list[ScoredCandidate],
    *,
    repo: Any = None,
    thumb_repo: Any = None,
    face_boxes_by_id: Mapping[int, Sequence[tuple[float, float, float, float]]] | None = None,
    target_count: int = 30,
    shortlist_cap: int | None = None,
    max_total_stage2: int = 220,
    max_uncached_disk_decodes: int = 60,
    burst_window_sec: float = 5.0,
    dhash_hamming_thresh: int = 12,
    cancel_check: Callable[[], bool] | None = None,
) -> list[ScoredCandidate]:
    """
    Run Stage 2 deep checks on the bounded shortlist plus immediate burst siblings:
    1. Stratifies up to ~60% of finalists across ``(year, month)`` buckets when
       ``>= 3`` months are present so late-year months are evaluated too.
    2. Thumbnail WebP exposure/dynamic-range adjustment (zero disk I/O).
    3. Cloud-safe upper-face focus scoring with persistent ``media_signatures`` caching
       and a hard ``max_uncached_disk_decodes`` budget.
    4. Head-to-head rapid burst winner picking.
    """
    if not candidates:
        return []
    if cancel_check is not None and cancel_check():
        return []

    cap = (
        int(shortlist_cap)
        if shortlist_cap is not None
        else min(max(int(target_count) * 3, 60), 180)
    )
    cap = max(1, min(cap, max_total_stage2))

    ranked = sorted(candidates, key=lambda c: (-c.user_tier, -c.score, -c.sharpness, c.media_id))

    month_groups: dict[tuple[int, int], list[ScoredCandidate]] = defaultdict(list)
    for c in ranked:
        if c.local_dt is not None:
            month_groups[(c.local_dt.year, c.local_dt.month)].append(c)

    finalists: list[ScoredCandidate] = []
    shortlist_ids: set[int] = set()
    if len(month_groups) >= 3:
        strat_budget = max(len(month_groups), int(round(cap * 0.60)))
        per_month = max(1, strat_budget // len(month_groups))
        # Round 1: stratified top candidates per populated month
        for mkey in sorted(month_groups.keys()):
            for c in month_groups[mkey][:per_month]:
                if len(finalists) >= cap:
                    break
                if c.media_id not in shortlist_ids:
                    shortlist_ids.add(c.media_id)
                    finalists.append(c)
            if len(finalists) >= cap:
                break
        # Round 2: fill remaining budget globally by score
        for c in ranked:
            if len(finalists) >= cap:
                break
            if c.media_id not in shortlist_ids:
                shortlist_ids.add(c.media_id)
                finalists.append(c)
    else:
        finalists = ranked[:cap]
        shortlist_ids = {c.media_id for c in finalists}

    shortlist: list[ScoredCandidate] = list(finalists)

    # Pull up to 4 immediate burst siblings per finalist, capped overall at <= max_total_stage2
    if len(shortlist) < max_total_stage2 and len(ranked) > cap:
        import bisect

        tail = ranked[cap:]
        by_stack: dict[int, list[tuple[int, ScoredCandidate]]] = defaultdict(list)
        timed_tail: list[tuple[float, int, ScoredCandidate]] = []
        for idx_t, cand in enumerate(tail):
            if cand.stack_parent_id is not None:
                by_stack[cand.stack_parent_id].append((idx_t, cand))
            if cand.ts is not None:
                timed_tail.append((cand.ts, idx_t, cand))
        timed_tail.sort(key=lambda item: item[0])
        timed_ts = [item[0] for item in timed_tail]

        for fin in finalists:
            if len(shortlist) >= max_total_stage2:
                break
            matches: list[tuple[int, ScoredCandidate]] = []
            seen_match: set[int] = set()
            if fin.stack_parent_id is not None:
                for idx_t, cand in by_stack.get(fin.stack_parent_id, ()):
                    if cand.media_id not in shortlist_ids and cand.media_id not in seen_match:
                        seen_match.add(cand.media_id)
                        matches.append((idx_t, cand))
            if fin.ts is not None and timed_ts:
                lo = bisect.bisect_left(timed_ts, fin.ts - burst_window_sec)
                hi = bisect.bisect_right(timed_ts, fin.ts + burst_window_sec)
                for j in range(lo, hi):
                    _ts_v, idx_t, cand = timed_tail[j]
                    if cand.media_id in shortlist_ids or cand.media_id in seen_match:
                        continue
                    if _are_rapid_burst_siblings(
                        fin,
                        cand,
                        burst_window_sec=burst_window_sec,
                        dhash_hamming_thresh=dhash_hamming_thresh,
                    ):
                        seen_match.add(cand.media_id)
                        matches.append((idx_t, cand))
            if not matches:
                continue
            matches.sort(key=lambda item: item[0])
            added_for_fin = 0
            for _idx_t, cand in matches:
                shortlist_ids.add(cand.media_id)
                shortlist.append(cand)
                added_for_fin += 1
                if added_for_fin >= 4 or len(shortlist) >= max_total_stage2:
                    break

    if cancel_check is not None and cancel_check():
        return []

    shortlist_id_list = [c.media_id for c in shortlist]

    # Resolve ThumbnailRepository lazily from repo.engine if not passed directly
    eff_thumb_repo = thumb_repo
    if eff_thumb_repo is None and repo is not None and hasattr(repo, "engine"):
        try:
            from src.db.thumbnail_repository import ThumbnailRepository

            eff_thumb_repo = ThumbnailRepository(repo.engine)
        except Exception:
            eff_thumb_repo = None

    # Fetch WebP thumbnails once for both exposure scoring and cloud-safe face fallback
    thumb_blobs: dict[int, bytes] = {}
    if eff_thumb_repo is not None:
        try:
            thumb_blobs = eff_thumb_repo.get_webp_blobs_batch(shortlist_id_list)
        except Exception:
            thumb_blobs = {}

    if cancel_check is not None and cancel_check():
        return []

    # Fetch cached face_sharpness matching mtime
    cached_fs: dict[int, tuple[int, float]] = {}
    if eff_thumb_repo is not None and hasattr(eff_thumb_repo, "get_face_sharpness_batch"):
        try:
            cached_fs = eff_thumb_repo.get_face_sharpness_batch(shortlist_id_list)
        except Exception:
            cached_fs = {}

    # Fetch face boxes for shortlisted items if not provided by caller
    eff_face_boxes: Mapping[int, Sequence[tuple[float, float, float, float]]] = {}
    if face_boxes_by_id is not None:
        eff_face_boxes = face_boxes_by_id
    elif repo is not None and hasattr(repo, "engine"):
        try:
            cat_conn = repo.engine.catalog_conn()
            fetched_boxes: dict[int, list[tuple[float, float, float, float]]] = defaultdict(list)
            for chunk in iter_chunks(shortlist_id_list, 500):
                ph = ",".join("?" for _ in chunk)
                rows = cat_conn.execute(
                    f"""
                    SELECT media_id, rect_x, rect_y, rect_w, rect_h
                    FROM media_people
                    WHERE media_id IN ({ph})
                      AND COALESCE(state, 0) >= 0
                      AND COALESCE(rect_w * rect_h, 0.0) >= 0.0025;
                    """,
                    chunk,
                ).fetchall()
                for r in rows:
                    fetched_boxes[int(r[0])].append(
                        (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
                    )
            eff_face_boxes = fetched_boxes
        except Exception:
            eff_face_boxes = {}

    new_fs_rows: list[tuple[int, int, float]] = []
    updated_map: dict[int, ScoredCandidate] = {}
    uncached_disk_decodes = 0
    disk_budget = max(0, int(max_uncached_disk_decodes))

    for idx, cand in enumerate(shortlist):
        if cancel_check is not None and (idx & 15) == 0 and cancel_check():
            return []
        mid = cand.media_id
        blob = thumb_blobs.get(mid)
        exp_delta = compute_thumbnail_exposure_delta(blob) if blob else 0.0

        new_fs = cand.face_sharpness
        prev_delta = _face_focus_delta(cand.face_sharpness) if cand.face_sharpness is not None else 0.0
        motion_refund = 0.0

        if new_fs is None and mid in cached_fs:
            c_mtime, c_val = cached_fs[mid]
            if cand.mtime == 0 or c_mtime == cand.mtime:
                new_fs = float(c_val)

        if new_fs is None and uncached_disk_decodes < disk_budget:
            boxes = eff_face_boxes.get(mid)
            if boxes:
                uncached_disk_decodes += 1
                computed = compute_face_region_sharpness(
                    cand.file_path or None,
                    boxes,
                    fallback_thumb_bytes=blob,
                )
                if computed is not None:
                    new_fs = float(computed)
                    new_fs_rows.append((mid, cand.mtime, new_fs))

        face_delta = 0.0
        if new_fs is not None:
            face_delta = _face_focus_delta(new_fs) - prev_delta
            if new_fs >= FACE_SHARP_THRESHOLD and cand.motion_risk_penalty < 0.0:
                motion_refund = -cand.motion_risk_penalty

        # Mild backlit close-up face penalty when face patch is dark against bright frame
        backlit_penalty = 0.0
        boxes_for_bl = eff_face_boxes.get(mid)
        if blob and boxes_for_bl:
            try:
                bx = max(boxes_for_bl, key=lambda b: b[2] * b[3])
                if bx[2] * bx[3] > 0.30:
                    import numpy as np
                    from PIL import Image

                    raw_b = blob[8:] if blob.startswith(_PG64_MAGIC) else blob
                    with Image.open(io.BytesIO(raw_b)) as t_img:
                        l_img = t_img.convert("L")
                        l_arr = np.asarray(l_img, dtype=np.float32)
                        if l_arr.size > 0 and float(np.percentile(l_arr, 95.0)) >= 230.0:
                            ih, iw = l_arr.shape
                            x0 = max(0, int(bx[0] * iw))
                            x1 = min(iw, int((bx[0] + bx[2]) * iw))
                            y0 = max(0, int(bx[1] * ih))
                            y1 = min(ih, int((bx[1] + bx[3]) * ih))
                            if x1 > x0 and y1 > y0 and float(np.mean(l_arr[y0:y1, x0:x1])) < 75.0:
                                backlit_penalty = -6.0
            except Exception:
                backlit_penalty = 0.0

        new_score = cand.score + exp_delta + face_delta + motion_refund + backlit_penalty
        new_motion = 0.0 if motion_refund > 0.0 else cand.motion_risk_penalty
        updated_map[mid] = replace(
            cand,
            score=float(new_score),
            face_sharpness=new_fs,
            motion_risk_penalty=float(new_motion),
        )

    if new_fs_rows and eff_thumb_repo is not None and hasattr(eff_thumb_repo, "put_face_sharpness_batch"):
        try:
            eff_thumb_repo.put_face_sharpness_batch(new_fs_rows)
        except Exception:
            pass

    refined_shortlist = [updated_map.get(c.media_id, c) for c in shortlist]
    burst_winners = _pick_burst_winners_head_to_head(
        refined_shortlist,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
    )
    rest = [c for c in candidates if c.media_id not in shortlist_ids]
    return burst_winners + rest


_MIH_SHIFTS: tuple[int, ...] = (0, 11, 22, 33, 44, 54)
_MIH_WIDTHS: tuple[int, ...] = (11, 11, 11, 11, 10, 10)
_MIH_MASKS: tuple[int, ...] = tuple((1 << w) - 1 for w in _MIH_WIDTHS)
_MIH_FLIPS: tuple[tuple[int, ...], ...] = tuple(
    tuple([0] + [1 << b for b in range(w)]) for w in _MIH_WIDTHS
)


def _dedupe_bursts_and_near_dups(
    candidates: list[ScoredCandidate],
    *,
    burst_window_sec: float,
    dhash_hamming_thresh: int,
    max_keepers: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[ScoredCandidate]:
    """Keep only the highest-scoring sharpest keeper per temporal burst or near-duplicate cluster."""
    import bisect

    if not candidates:
        return []
    if burst_window_sec <= 0.0 and dhash_hamming_thresh < 0:
        return list(candidates)

    ordered = sorted(
        candidates,
        key=lambda c: (-c.user_tier, -c.score, -c.sharpness, c.media_id),
    )
    keepers: list[ScoredCandidate] = []
    kept_ts: list[float] = []
    use_mih = 0 <= dhash_hamming_thresh <= 10
    bands: list[dict[int, list[int]]] = [{} for _ in range(6)] if use_mih else []
    kept_dhashes: list[int] = []

    for idx_c, cand in enumerate(ordered):
        if cancel_check is not None and (idx_c & 255) == 0 and cancel_check():
            return []
        if max_keepers is not None and len(keepers) >= max_keepers:
            break
        ts = cand.ts
        if burst_window_sec > 0.0 and ts is not None and kept_ts:
            pos = bisect.bisect_left(kept_ts, ts - burst_window_sec)
            if pos < len(kept_ts) and kept_ts[pos] <= ts + burst_window_sec:
                continue

        dh = cand.dhash
        is_dup = False
        if dhash_hamming_thresh >= 0 and dh is not None:
            if use_mih:
                for b_idx in range(6):
                    base = (dh >> _MIH_SHIFTS[b_idx]) & _MIH_MASKS[b_idx]
                    b_dict = bands[b_idx]
                    for fl in _MIH_FLIPS[b_idx]:
                        bucket = b_dict.get(base ^ fl)
                        if bucket:
                            for k_dh in bucket:
                                if (dh ^ k_dh).bit_count() <= dhash_hamming_thresh:
                                    is_dup = True
                                    break
                            if is_dup:
                                break
                    if is_dup:
                        break
            else:
                for k_dh in kept_dhashes:
                    if (dh ^ k_dh).bit_count() <= dhash_hamming_thresh:
                        is_dup = True
                        break
        if not is_dup:
            keepers.append(cand)
            if burst_window_sec > 0.0 and ts is not None:
                bisect.insort(kept_ts, ts)
            if dhash_hamming_thresh >= 0 and dh is not None:
                if use_mih:
                    for b_idx in range(6):
                        base = (dh >> _MIH_SHIFTS[b_idx]) & _MIH_MASKS[b_idx]
                        bands[b_idx].setdefault(base, []).append(dh)
                else:
                    kept_dhashes.append(dh)
    return keepers


def select_diverse_keepers(
    candidates: list[ScoredCandidate],
    *,
    max_items: int,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
    bucket_by: str = "day",
    cancel_check: Callable[[], bool] | None = None,
) -> list[ScoredCandidate]:
    """
    Deduplicate bursts/near-duplicates and spread top keepers across time buckets
    via deterministic round-robin selection.
    """
    if not candidates or max_items <= 0:
        return []

    pre_candidates = candidates
    if bucket_by != "month_then_day" and len(candidates) > max(2000, max_items * 8):
        raw_day_groups: dict[tuple[int, int, int], list[ScoredCandidate]] = defaultdict(list)
        for c in candidates:
            dt = c.local_dt
            dkey = (dt.year, dt.month, dt.day) if dt is not None else (0, 0, c.media_id % 9)
            raw_day_groups[dkey].append(c)
        n_days = max(1, len(raw_day_groups))
        per_day_cap = max(3, (max_items + n_days - 1) // n_days + 2)
        trimmed: list[ScoredCandidate] = []
        for dkey in sorted(raw_day_groups.keys()):
            if cancel_check is not None and cancel_check():
                return []
            day_keepers = _dedupe_bursts_and_near_dups(
                raw_day_groups[dkey],
                burst_window_sec=burst_window_sec,
                dhash_hamming_thresh=dhash_hamming_thresh,
                max_keepers=per_day_cap,
                cancel_check=cancel_check,
            )
            trimmed.extend(day_keepers)
        pre_candidates = trimmed

    keepers = _dedupe_bursts_and_near_dups(
        pre_candidates,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        cancel_check=cancel_check,
    )
    if not keepers:
        return []

    buckets: dict[tuple[int, int, int], list[ScoredCandidate]] = defaultdict(list)
    if bucket_by == "month_then_day":
        month_buckets: dict[tuple[int, int], list[ScoredCandidate]] = defaultdict(list)
        for c in keepers:
            dt = c.local_dt
            mkey = (dt.year, dt.month) if dt is not None else (0, 0)
            month_buckets[mkey].append(c)
        if len(month_buckets) == 1:
            for c in keepers:
                dt = c.local_dt
                dkey = (dt.year, dt.month, dt.day) if dt is not None else (0, 0, c.media_id % 9)
                buckets[dkey].append(c)
        else:
            for (yr, mo), items in month_buckets.items():
                buckets[(yr, mo, 0)] = items
    else:
        for c in keepers:
            dt = c.local_dt
            dkey = (dt.year, dt.month, dt.day) if dt is not None else (0, 0, c.media_id % 9)
            buckets[dkey].append(c)

    ordered_keys = sorted(buckets.keys())
    ranked_buckets: list[list[ScoredCandidate]] = []
    for k in ordered_keys:
        items = sorted(
            buckets[k],
            key=lambda c: (-c.user_tier, -c.score, -c.sharpness, c.media_id),
        )
        if seed > 0 and len(items) > 1:
            top_n = items[: min(len(items), 4)]
            rest = items[min(len(items), 4) :]
            rng = random.Random(seed * 1009 + hash(k))
            rng.shuffle(top_n)
            items = top_n + rest
        ranked_buckets.append(items)

    # Score-first diversity-penalized selection across time buckets.
    # Avoids chronological bias so standout shots from any month rise to the top,
    # while spreading equal-quality shots across distinct days/months without
    # letting low-score filler displace strong event-day keepers.
    diversity_penalty = 8.0
    distinct_months = {
        (k[0], k[1]) for k in ordered_keys if k[0] > 0 and k[1] > 0
    }
    use_month_spread = bucket_by == "day" and len(distinct_months) >= 3
    month_penalty = 3.5 if use_month_spread else 0.0
    bucket_months = [(k[0], k[1]) for k in ordered_keys]
    use_soft_cap = len(ranked_buckets) > 1
    soft_cap = max(3, (max_items + 2) // 3) if use_soft_cap else max_items

    picked_per_bucket: list[int] = [0] * len(ranked_buckets)
    picked_per_month: dict[tuple[int, int], int] = defaultdict(int)

    def _heap_entry(b_idx: int, item_idx: int, picked_cnt: int) -> tuple[float, int, float, float, int, int, int]:
        c = ranked_buckets[b_idx][item_idx]
        m_pen = month_penalty * picked_per_month[bucket_months[b_idx]] if use_month_spread else 0.0
        eff_rank = (c.user_tier * 0.25) + c.score - (diversity_penalty * picked_cnt) - m_pen
        return (-eff_rank, -c.user_tier, -c.score, -c.sharpness, c.media_id, b_idx, item_idx)

    heap: list[tuple[float, int, float, float, int, int, int]] = []
    deferred: list[tuple[float, int, float, float, int, int, int]] = []
    for b_idx, b in enumerate(ranked_buckets):
        if b:
            heapq.heappush(heap, _heap_entry(b_idx, 0, 0))

    selected: list[ScoredCandidate] = []
    used_ids: set[int] = set()
    while len(selected) < max_items and (heap or deferred):
        if not heap:
            heap = deferred
            deferred = []
            heapq.heapify(heap)
        neg_eff, _neg_tier, _neg_score, _neg_sh, _mid, b_idx, item_idx = heapq.heappop(heap)
        # Re-evaluate lazily when month pick counts increased since push
        if use_month_spread:
            fresh = _heap_entry(b_idx, item_idx, picked_per_bucket[b_idx])
            if fresh[0] > neg_eff + 1e-6:
                heapq.heappush(heap, fresh)
                continue
        cand = ranked_buckets[b_idx][item_idx]
        if cand.media_id not in used_ids:
            used_ids.add(cand.media_id)
            selected.append(cand)
            picked_per_bucket[b_idx] += 1
            if use_month_spread:
                picked_per_month[bucket_months[b_idx]] += 1
        next_idx = item_idx + 1
        if next_idx < len(ranked_buckets[b_idx]):
            entry = _heap_entry(b_idx, next_idx, picked_per_bucket[b_idx])
            if use_soft_cap and picked_per_bucket[b_idx] >= soft_cap:
                deferred.append(entry)
            else:
                heapq.heappush(heap, entry)

    return selected


def _fetch_catalog_candidates(
    repo: Any,
    media_ids: list[int],
    *,
    exclude_docs_screenshots: bool,
    cancel_check: Callable[[], bool] | None = None,
) -> list[Any]:
    conn = repo.engine.catalog_conn()
    doc_clause = (
        f" AND {screenshot_doc_sql_clause('m', include=False, mode='all')}"
        if exclude_docs_screenshots
        else ""
    )
    select_body = f"""
        SELECT m.id, m.is_video, m.is_favourite, m.rating, m.flag, m.is_rejected,
               m.date_taken, m.mtime, m.lat, m.lon,
               m.location_city AS city, m.location_country AS country,
               m.caption, m.edited_at, m.camera_model,
               m.iso, m.f_number, m.exposure_time, m.focal_length, m.focal_length_35mm,
               f.path AS folder_path, m.filename
        FROM media m
        LEFT JOIN folders f ON f.id = m.folder_id
        WHERE COALESCE(m.is_missing, 0) = 0
          AND COALESCE(m.is_rejected, 0) = 0
          AND NOT (COALESCE(m.rating, 0) IN (1, 2) AND COALESCE(m.is_favourite, 0) = 0 AND COALESCE(m.flag, 0) != 1)
          {doc_clause}
    """
    rows: list[Any] = []
    if len(media_ids) > 5000:
        id_set = set(media_ids)
        cur = conn.execute(select_body + ";")
        seen = 0
        for r in cur:
            if cancel_check is not None and (seen & 4095) == 0 and cancel_check():
                return []
            seen += 1
            if int(r[0]) in id_set:
                rows.append(r)
        return rows
    for chunk in iter_chunks(media_ids, 999):
        if cancel_check is not None and cancel_check():
            return []
        ph = ",".join("?" for _ in chunk)
        fetched = conn.execute(
            f"{select_body} AND m.id IN ({ph});",
            chunk,
        ).fetchall()
        rows.extend(fetched)
    return rows


def _fetch_confirmed_people_and_face_areas(
    repo: Any,
    media_ids: list[int],
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[set[int], dict[int, float]]:
    if not media_ids:
        return set(), {}
    conn = repo.engine.catalog_conn()
    people_ids: set[int] = set()
    face_areas: dict[int, float] = {}
    if len(media_ids) > 5000:
        id_set = set(media_ids)
        cur = conn.execute(
            """
            SELECT media_id, COALESCE(state, 0), COALESCE(rect_w * rect_h, 0.0)
            FROM media_people
            WHERE COALESCE(state, 0) >= 0;
            """
        )
        seen = 0
        for mid_v, state_v, area_v in cur:
            if cancel_check is not None and (seen & 4095) == 0 and cancel_check():
                return set(), {}
            seen += 1
            mid = int(mid_v)
            if mid not in id_set:
                continue
            if int(state_v or 0) == 1:
                people_ids.add(mid)
            area_f = float(area_v or 0.0)
            if area_f > face_areas.get(mid, 0.0):
                face_areas[mid] = area_f
        return people_ids, face_areas
    for chunk in iter_chunks(media_ids, 999):
        if cancel_check is not None and cancel_check():
            return set(), {}
        ph = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT media_id, COALESCE(state, 0), COALESCE(rect_w * rect_h, 0.0)
            FROM media_people
            WHERE media_id IN ({ph}) AND COALESCE(state, 0) >= 0;
            """,
            chunk,
        ).fetchall()
        for mid_v, state_v, area_v in rows:
            mid = int(mid_v)
            if int(state_v or 0) == 1:
                people_ids.add(mid)
            area_f = float(area_v or 0.0)
            if area_f > face_areas.get(mid, 0.0):
                face_areas[mid] = area_f
    return people_ids, face_areas


def _fetch_signatures_v2(
    repo: Any,
    media_ids: list[int],
    *,
    thumb_repo: Any = None,
    mtimes_by_id: Mapping[int, int] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[dict[int, float], dict[int, int], dict[int, float]]:
    sharpness: dict[int, float] = {}
    dhashes: dict[int, int] = {}
    face_sharpness: dict[int, float] = {}
    if not media_ids:
        return sharpness, dhashes, face_sharpness
    try:
        tconn = repo.engine.thumbnails_conn()
        has_fs_col = False
        try:
            cols = {r[1] for r in tconn.execute("PRAGMA table_info(media_signatures);").fetchall()}
            has_fs_col = "face_sharpness" in cols
        except Exception:
            has_fs_col = False

        select_cols = (
            "media_id, COALESCE(sharpness, 0.0), dhash64, mtime, face_sharpness"
            if has_fs_col
            else "media_id, COALESCE(sharpness, 0.0), dhash64, mtime, NULL"
        )
        if len(media_ids) > 5000:
            id_set = set(media_ids)
            cur = tconn.execute(f"SELECT {select_cols} FROM media_signatures;")
            seen = 0
            for mid, sh, dh, mt_v, fs_v in cur:
                if cancel_check is not None and (seen & 4095) == 0 and cancel_check():
                    return {}, {}, {}
                seen += 1
                mid_i = int(mid)
                if mid_i not in id_set:
                    continue
                sharpness[mid_i] = float(sh or 0.0)
                if dh is not None:
                    dhashes[mid_i] = int(dh) & 0xFFFFFFFFFFFFFFFF
                if fs_v is not None:
                    exp_mt = mtimes_by_id.get(mid_i) if mtimes_by_id is not None else None
                    if exp_mt is None or int(mt_v or 0) == int(exp_mt):
                        face_sharpness[mid_i] = float(fs_v)
            return sharpness, dhashes, face_sharpness
        for chunk in iter_chunks(media_ids, 999):
            if cancel_check is not None and cancel_check():
                return {}, {}, {}
            ph = ",".join("?" for _ in chunk)
            rows = tconn.execute(
                f"SELECT {select_cols} FROM media_signatures WHERE media_id IN ({ph});",
                chunk,
            ).fetchall()
            for mid, sh, dh, mt_v, fs_v in rows:
                mid_i = int(mid)
                sharpness[mid_i] = float(sh or 0.0)
                if dh is not None:
                    dhashes[mid_i] = int(dh) & 0xFFFFFFFFFFFFFFFF
                if fs_v is not None:
                    exp_mt = mtimes_by_id.get(mid_i) if mtimes_by_id is not None else None
                    if exp_mt is None or int(mt_v or 0) == int(exp_mt):
                        face_sharpness[mid_i] = float(fs_v)
    except Exception:
        pass
    return sharpness, dhashes, face_sharpness


def _compute_3layer_excluded_doc_ids(
    repo: Any,
    *,
    thumb_repo: Any = None,
    semantic_repo: Any = None,
) -> frozenset[int]:
    """
    Compute full 3-layer doc/screenshot exclusion IDs (Layer 1 SQL/EXIF,
    Layer 2 cached pixel heuristic, Layer 3 cached semantic subject vectors
    without triggering ONNX model loading).
    """
    try:
        from src.core.screenshot_detector import (
            CLIP_DOC_SCREENSHOT_SUBJECT_KEYS,
            CLIP_DOC_SCREENSHOT_THRESHOLDS,
            CLIP_SCREENSHOT_SUBJECT_KEYS,
            compute_hidden_doc_screenshot_ids,
            get_doc_screen_media_ids,
        )

        eff_thumb = thumb_repo
        if eff_thumb is None and hasattr(repo, "engine"):
            try:
                from src.db.thumbnail_repository import ThumbnailRepository

                eff_thumb = ThumbnailRepository(repo.engine)
            except Exception:
                eff_thumb = None

        pixel_ids = get_doc_screen_media_ids(eff_thumb) if eff_thumb is not None else ()
        doc_boost: set[int] = set()
        scr_boost: set[int] = set()

        if semantic_repo is not None:
            try:
                import numpy as np

                mat_ids, mat_vecs = semantic_repo.load_matrix()
                subj_vecs = dict(semantic_repo.get_subject_vectors() or {})
                if (
                    mat_ids is not None
                    and mat_vecs is not None
                    and mat_ids.size > 0
                    and any(k in subj_vecs for k in CLIP_DOC_SCREENSHOT_SUBJECT_KEYS)
                ):
                    model_id = "mobileclip2_s2"
                    if hasattr(semantic_repo, "get_stored_model_id"):
                        stored = semantic_repo.get_stored_model_id()
                        if stored:
                            model_id = str(stored).strip().lower()
                    thr = float(CLIP_DOC_SCREENSHOT_THRESHOLDS.get(model_id, 0.265))
                    mat_f = mat_vecs.astype(np.float32, copy=False)
                    for key in CLIP_DOC_SCREENSHOT_SUBJECT_KEYS:
                        q = subj_vecs.get(key)
                        if q is None:
                            continue
                        qv = np.asarray(q, dtype=np.float32)
                        if qv.shape[0] != mat_f.shape[1]:
                            continue
                        sims = mat_f @ qv
                        hits = mat_ids[sims >= thr]
                        target = scr_boost if key in CLIP_SCREENSHOT_SUBJECT_KEYS else doc_boost
                        for mid in hits:
                            imid = int(mid)
                            if imid > 0:
                                target.add(imid)
            except Exception:
                pass

        return compute_hidden_doc_screenshot_ids(
            repo.engine.catalog_conn(),
            pixel_media_ids=pixel_ids,
            doc_boost_ids=sorted(doc_boost),
            screenshot_boost_ids=sorted(scr_boost),
        )
    except Exception:
        return frozenset()


def select_by_quality_preset(
    candidates: Sequence[ScoredCandidate],
    preset: str,
    total_scope_count: int,
) -> list[int]:
    """
    Filter pre-ranked ``ScoredCandidate`` items by an adaptive quality preset
    (``'strict'``, ``'balanced'``, or ``'broad'``) so weak filler is excluded.

    Legacy modes (``'top_15'``, ``'top_20'``, ``'top_30'``, ``'top_10_pct'``)
    continue to be accepted cleanly.
    """
    if not candidates:
        return []
    mode = str(preset or "balanced").strip().lower()
    if mode in ("top_15", "top_20", "top_30", "top_10_pct") or mode.isdigit():
        lim = resolve_best_shots_limit(mode, max(total_scope_count, len(candidates)))
        return [c.media_id for c in candidates[:lim]]

    scope_n = max(1, int(total_scope_count or len(candidates)))
    unrated_scores = [c.score for c in candidates if c.user_tier == 0]
    top_unrated = max(unrated_scores) if unrated_scores else max(c.score for c in candidates)

    if mode == "strict":
        cap = min(40, max(5, round(0.08 * scope_n)))
        floor = max(24.0, top_unrated * 0.72)
        min_keep = min(3, len(candidates))
    elif mode == "broad":
        cap = min(400, max(15, round(0.25 * scope_n)))
        floor = max(19.0, top_unrated * 0.50)
        min_keep = min(5, len(candidates))
    else:  # balanced (default)
        cap = min(120, max(10, round(0.15 * scope_n)))
        floor = max(20.0, top_unrated * 0.58)
        min_keep = min(5, len(candidates))

    selected: list[int] = []
    for c in candidates:
        if len(selected) >= cap:
            break
        if c.user_tier > 0 or c.score >= floor or len(selected) < min_keep:
            selected.append(c.media_id)
    return selected


def score_and_select_best_shots_candidates(
    repo: Any,
    media_ids: Sequence[int],
    *,
    exclude_docs_screenshots: bool = True,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
    max_pool_items: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
    thumb_repo: Any = None,
    semantic_repo: Any = None,
    enable_stage2: bool = True,
    allow_text_encode: bool = True,
    max_uncached_disk_decodes: int = 60,
    on_stage1_ready: Callable[[list[ScoredCandidate]], None] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> list[ScoredCandidate]:
    """
    Score, refine (Stage 2), burst-deduplicate, and time-spread the Best Shots pool,
    returning ranked ``ScoredCandidate`` objects so callers can apply instant
    ``Strict`` / ``Balanced`` / ``Broad`` quality-threshold slicing.

    When ``on_stage1_ready`` is provided, Phase A (Stage 1, zero disk I/O) emits its
    selected candidates immediately before Phase B (Stage 2) refines the shortlist.
    """
    unique_ids = list(dict.fromkeys(int(mid) for mid in media_ids if mid is not None))
    if not unique_ids:
        return []

    if on_progress is not None:
        on_progress("Scoring…")

    rows = _fetch_catalog_candidates(
        repo,
        unique_ids,
        exclude_docs_screenshots=False,
        cancel_check=cancel_check,
    )
    if not rows or (cancel_check is not None and cancel_check()):
        return []

    if exclude_docs_screenshots:
        hidden_ids = _compute_3layer_excluded_doc_ids(
            repo,
            thumb_repo=thumb_repo,
            semantic_repo=semantic_repo,
        )
        if hidden_ids:
            rows = [r for r in rows if int(_read_val(r, "id")) not in hidden_ids]
            if not rows:
                return []

    still_rows = [r for r in rows if not bool(int(_read_val(r, "is_video", 0) or 0))]
    pool_rows = still_rows if still_rows else rows
    pool_ids = [int(_read_val(r, "id")) for r in pool_rows]
    mtimes_by_id = {int(_read_val(r, "id")): int(_read_val(r, "mtime", 0) or 0) for r in pool_rows}

    people_ids, face_area_by_id = _fetch_confirmed_people_and_face_areas(
        repo, pool_ids, cancel_check=cancel_check
    )
    if cancel_check is not None and cancel_check():
        return []

    sharpness_by_id, dhash_by_id, face_sharpness_by_id = _fetch_signatures_v2(
        repo,
        pool_ids,
        thumb_repo=thumb_repo,
        mtimes_by_id=mtimes_by_id,
        cancel_check=cancel_check,
    )
    if cancel_check is not None and cancel_check():
        return []

    aesthetic_boost_by_id: dict[int, float] = {}
    if semantic_repo is not None:
        aesthetic_boost_by_id = compute_clip_aesthetic_scores(
            semantic_repo,
            pool_ids,
            allow_text_encode=allow_text_encode,
            cancel_cb=cancel_check,
        )
        if cancel_check is not None and cancel_check():
            return []

    candidates = score_media_rows(
        pool_rows,
        sharpness_by_id,
        people_ids,
        dhash_by_id,
        normalize_sharpness=True,
        face_area_by_id=face_area_by_id,
        face_sharpness_by_id=face_sharpness_by_id,
        aesthetic_boost_by_id=aesthetic_boost_by_id,
    )

    target_max = (
        max(1, int(max_pool_items))
        if max_pool_items is not None
        else len(candidates)
    )

    if on_stage1_ready is not None and candidates:
        if cancel_check is not None and cancel_check():
            return []
        stage1_selected = select_diverse_keepers(
            candidates,
            max_items=target_max,
            burst_window_sec=burst_window_sec,
            dhash_hamming_thresh=dhash_hamming_thresh,
            seed=seed,
            bucket_by="day",
            cancel_check=cancel_check,
        )
        if cancel_check is not None and cancel_check():
            return []
        on_stage1_ready(stage1_selected)
        if not enable_stage2:
            return stage1_selected

    if enable_stage2 and candidates:
        if cancel_check is not None and cancel_check():
            return []
        if on_progress is not None:
            on_progress("Refining…")
        candidates = refine_shortlist_stage2(
            candidates,
            repo=repo,
            thumb_repo=thumb_repo,
            target_count=min(target_max, 50),
            max_uncached_disk_decodes=max_uncached_disk_decodes,
            cancel_check=cancel_check,
        )
        if cancel_check is not None and cancel_check():
            return []

    return select_diverse_keepers(
        candidates,
        max_items=target_max,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        seed=seed,
        bucket_by="day",
        cancel_check=cancel_check,
    )


def score_and_select_best_shots_pool(
    repo: Any,
    media_ids: Sequence[int],
    *,
    exclude_docs_screenshots: bool = True,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
    max_pool_items: int | None = None,
    cancel_check: Callable[[], bool] | None = None,
    thumb_repo: Any = None,
    semantic_repo: Any = None,
    enable_stage2: bool = True,
    allow_text_encode: bool = True,
) -> list[int]:
    """
    Score, refine (Stage 2), burst-deduplicate, and time-spread the Best Shots pool
    (up to ``max_pool_items`` or all eligible keepers) so callers can re-slice
    different density limits without re-querying SQLite.
    """
    selected = score_and_select_best_shots_candidates(
        repo,
        media_ids,
        exclude_docs_screenshots=exclude_docs_screenshots,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        seed=seed,
        max_pool_items=max_pool_items,
        cancel_check=cancel_check,
        thumb_repo=thumb_repo,
        semantic_repo=semantic_repo,
        enable_stage2=enable_stage2,
        allow_text_encode=allow_text_encode,
    )
    return [c.media_id for c in selected]


def score_and_select_best_shots(
    repo: Any,
    media_ids: Sequence[int],
    *,
    limit_mode: str = "top_20",
    exclude_docs_screenshots: bool = True,
    burst_window_sec: float = 120.0,
    dhash_hamming_thresh: int = 10,
    seed: int = 0,
    thumb_repo: Any = None,
    semantic_repo: Any = None,
    enable_stage2: bool = True,
    allow_text_encode: bool = True,
) -> list[int]:
    """
    Score, refine (Stage 2), burst-deduplicate, and time-spread ``media_ids``
    using indexed ``catalog.db``, ``thumbnails.db``, and optional
    ``semantic_vectors.db`` metadata, returning the top ``limit_mode`` IDs.
    """
    ordered_keepers = score_and_select_best_shots_pool(
        repo,
        media_ids,
        exclude_docs_screenshots=exclude_docs_screenshots,
        burst_window_sec=burst_window_sec,
        dhash_hamming_thresh=dhash_hamming_thresh,
        seed=seed,
        thumb_repo=thumb_repo,
        semantic_repo=semantic_repo,
        enable_stage2=enable_stage2,
        allow_text_encode=allow_text_encode,
    )
    unique_ids = list(dict.fromkeys(int(mid) for mid in media_ids if mid is not None))
    if not ordered_keepers:
        return []
    limit = resolve_best_shots_limit(limit_mode, len(unique_ids) or len(ordered_keepers))
    return ordered_keepers[:limit]
