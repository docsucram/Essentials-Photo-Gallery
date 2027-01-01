"""
Optional On-Device Semantic AI Search & Subjects Engine (MobileCLIP2-S2 ONNX Add-on).

Architecture highlights:
- Dedicated `semantic_vectors.db` (separate from `catalog.db`) storing L2-normalized
  float16 embeddings (512-d -> 1 KB/photo) indexed strictly from cached thumbnails.
- Strict model-version isolation (`mobileclip2_s2` vs legacy `mobileclip_s1`) stored
  in separate subdirectories and `semantic_meta.model_id` so vector spaces never mix.
- Built-in `SUBJECT_PRESETS` with per-subject calibrated similarity thresholds so the
  Navigation Pane shows real matched counts instead of raw total library counts.
- Optional ~162 MB ONNX add-on download via Options -> Add-ons with HTTP Range resume
  and atomic `.part` replacement.
- Reciprocal Rank Fusion (`fuse_semantic_and_fts_scores`) blending natural-language
  semantic matches with SQLite FTS5 keyword/tag/OCR matches.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from src.utils.paths import get_app_data_dir

logger = logging.getLogger(__name__)

DEFAULT_SEMANTIC_MODEL_ID = "mobileclip2_s2"
LEGACY_S1_MODEL_ID = "mobileclip_s1"
DEFAULT_MODEL_ID = DEFAULT_SEMANTIC_MODEL_ID
MODEL_VERSION_ID = "mobileclip2_s2"
EMBED_DIM = 512
DEFAULT_HYBRID_VISUAL_THRESHOLD = 0.23

SEMANTIC_MODEL_SPECS: dict[str, dict[str, Any]] = {
    DEFAULT_SEMANTIC_MODEL_ID: {
        "model_id": DEFAULT_SEMANTIC_MODEL_ID,
        "model_ver": "mobileclip2_s2",
        "display_name": "MobileCLIP2-S2",
        "subdir": "mobileclip2_s2",
        "embedding_dim": 512,
        "image_size": 256,
        "pad_token_id": 0,
        "min_threshold": 0.16,
        "default_threshold": 0.23,
        "max_threshold": 0.34,
        "approx_size_mb": 162,
        "files": (
            (
                "mobileclip2_s2_image_fp16.onnx",
                "https://huggingface.co/AX1Y2JP/MobileCLIP2-S2-ONNX/resolve/main/onnx/vision_model_fp16.onnx",
                71_548_081,
            ),
            (
                "mobileclip2_s2_text.onnx",
                "https://huggingface.co/AX1Y2JP/MobileCLIP2-S2-ONNX/resolve/main/onnx/text_model_int8.onnx",
                95_943_959,
            ),
            (
                "tokenizer.json",
                "https://huggingface.co/AX1Y2JP/MobileCLIP2-S2-ONNX/resolve/main/tokenizer.json",
                1_878_452,
            ),
        ),
    },
    LEGACY_S1_MODEL_ID: {
        "model_id": LEGACY_S1_MODEL_ID,
        "model_ver": "mobileclip_s1_fp16",
        "display_name": "MobileCLIP-S1",
        "subdir": "mobileclip_s1",
        "embedding_dim": 512,
        "image_size": 256,
        "pad_token_id": 0,
        "min_threshold": 0.10,
        "default_threshold": 0.15,
        "max_threshold": 0.28,
        "approx_size_mb": 105,
        "files": (
            (
                "mobileclip_s1_image_fp16.onnx",
                "https://huggingface.co/Xenova/mobileclip_s1/resolve/main/onnx/vision_model_fp16.onnx",
                43_211_279,
            ),
            (
                "mobileclip_s1_text.onnx",
                "https://huggingface.co/Xenova/mobileclip_s1/resolve/main/onnx/text_model_int8.onnx",
                64_117_260,
            ),
            (
                "tokenizer.json",
                "https://huggingface.co/Xenova/mobileclip_s1/resolve/main/tokenizer.json",
                2_224_081,
            ),
        ),
    },
}

SEMANTIC_MODEL_FILES: tuple[tuple[str, str, int], ...] = SEMANTIC_MODEL_SPECS[DEFAULT_SEMANTIC_MODEL_ID]["files"]
SEMANTIC_ADDON_SIZE_MB: int = int(SEMANTIC_MODEL_SPECS[DEFAULT_SEMANTIC_MODEL_ID]["approx_size_mb"])

_CLIP_CONTRACTIONS: tuple[str, ...] = ("'s", "'t", "'re", "'ve", "'m", "'ll", "'d")


def _bytes_to_unicode() -> dict[int, str]:
    """Return OpenAI CLIP / GPT-2 byte-to-unicode lookup table."""
    bs = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {b: chr(c) for b, c in zip(bs, cs)}


def _split_clip_pretokens(text: str) -> list[str]:
    """
    Reproduce CLIP's Unicode pre-tokenizer regex:
    `'s|'t|'re|'ve|'m|'ll|'d|[\\p{L}]+|[\\p{N}]|[^\\s\\p{L}\\p{N}]+`
    """
    tokens: list[str] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        matched_contraction = False
        for suffix in _CLIP_CONTRACTIONS:
            if text.startswith(suffix, i):
                tokens.append(suffix)
                i += len(suffix)
                matched_contraction = True
                break
        if matched_contraction:
            continue
        if ch.isalpha():
            j = i + 1
            while j < n and text[j].isalpha():
                j += 1
            tokens.append(text[i:j])
            i = j
        elif ch.isnumeric():
            tokens.append(ch)
            i += 1
        else:
            j = i + 1
            while j < n:
                cj = text[j]
                if cj.isspace() or cj.isalpha() or cj.isnumeric():
                    break
                if any(text.startswith(suffix, j) for suffix in _CLIP_CONTRACTIONS):
                    break
                j += 1
            tokens.append(text[i:j])
            i = j
    return tokens


class _ClipBpeTokenizer:
    """Pure-Python CLIP BPE tokenizer driven directly by HuggingFace `tokenizer.json`."""

    def __init__(self, tokenizer_json_path: Path | str) -> None:
        raw = json.loads(Path(tokenizer_json_path).read_text(encoding="utf-8"))
        model = raw.get("model", {})
        self.vocab: dict[str, int] = {str(k): int(v) for k, v in model.get("vocab", {}).items()}
        self.end_of_word_suffix: str = str(model.get("end_of_word_suffix", "</w>"))
        self.sot_id: int = int(self.vocab.get("<|startoftext|>", 49406))
        self.eot_id: int = int(self.vocab.get("<|endoftext|>", 49407))
        self.unk_id: int = int(self.vocab.get(str(model.get("unk_token", "<|endoftext|>")), self.eot_id))
        # MobileCLIP / OpenCLIP strictly pads with token ID 0 (never EOT).
        self.pad_id: int = 0

        self.bpe_ranks: dict[tuple[str, str], int] = {}
        rank_idx = 0
        for merge in model.get("merges", ()):
            if isinstance(merge, (list, tuple)) and len(merge) == 2:
                self.bpe_ranks[(str(merge[0]), str(merge[1]))] = rank_idx
                rank_idx += 1
            elif isinstance(merge, str) and not merge.startswith("#version:"):
                parts = merge.split(" ")
                if len(parts) == 2:
                    self.bpe_ranks[(parts[0], parts[1])] = rank_idx
                    rank_idx += 1

        self._byte_encoder = _bytes_to_unicode()
        self._cache: dict[str, list[str]] = {}

    def _bpe(self, token: str) -> list[str]:
        if not token:
            return []
        cached = self._cache.get(token)
        if cached is not None:
            return cached

        if len(token) == 1:
            word = [token + self.end_of_word_suffix]
        else:
            word = list(token[:-1]) + [token[-1] + self.end_of_word_suffix]

        while len(word) > 1:
            pairs = {(word[i], word[i + 1]) for i in range(len(word) - 1)}
            bigram = min(pairs, key=lambda p: self.bpe_ranks.get(p, float("inf")))
            if bigram not in self.bpe_ranks:
                break
            first, second = bigram
            new_word: list[str] = []
            idx = 0
            while idx < len(word):
                if idx < len(word) - 1 and word[idx] == first and word[idx + 1] == second:
                    new_word.append(first + second)
                    idx += 2
                else:
                    new_word.append(word[idx])
                    idx += 1
            word = new_word

        self._cache[token] = word
        return word

    def encode(self, prompt: str, context_len: int = 77) -> tuple[np.ndarray, np.ndarray]:
        normalized = unicodedata.normalize("NFC", prompt or "")
        normalized = re.sub(r"\s+", " ", normalized).strip().lower()
        piece_ids: list[int] = []
        for raw_tok in _split_clip_pretokens(normalized):
            encoded = "".join(self._byte_encoder[b] for b in raw_tok.encode("utf-8"))
            for sub in self._bpe(encoded):
                piece_ids.append(self.vocab.get(sub, self.unk_id))

        max_tokens = max(0, int(context_len) - 2)
        seq = [self.sot_id, *piece_ids[:max_tokens], self.eot_id]
        input_ids = np.full((1, int(context_len)), self.pad_id, dtype=np.int64)
        attention_mask = np.zeros((1, int(context_len)), dtype=np.int64)
        used = min(len(seq), int(context_len))
        if used > 0:
            input_ids[0, :used] = seq[:used]
            attention_mask[0, :used] = 1
        return input_ids, attention_mask


def _select_embedding_output(
    sess: Any, outputs: Sequence[Any], preferred_name: str
) -> np.ndarray:
    """Pick the named pooled projection output (fallback to first 2D tensor or index 0)."""
    try:
        out_metas = sess.get_outputs()
        for idx, meta in enumerate(out_metas):
            if getattr(meta, "name", None) == preferred_name and idx < len(outputs):
                return np.asarray(outputs[idx])
    except Exception:
        pass
    for arr in outputs:
        np_arr = np.asarray(arr)
        if np_arr.ndim == 2:
            return np_arr
    return np.asarray(outputs[0])

# 12 curated built-in Subject presets: (key, label, prompts, calibrated_threshold)
# Thresholds calibrated to MobileCLIP-S1 FP16 image / INT8 text cosine scale (~0.13-0.26).
from src.core.subject_catalog import (
    DEFAULT_PINNED_SUBJECT_KEYS,
    EXPANDED_SUBJECT_PRESETS,
    get_all_subject_presets,
    get_preset_by_key,
)

SUBJECT_PRESETS: tuple[tuple[str, str, tuple[str, ...], float], ...] = tuple(
    (p.key, p.label, p.prompts, p.threshold)
    for p in EXPANDED_SUBJECT_PRESETS
    if p.key in set(DEFAULT_PINNED_SUBJECT_KEYS)
)


def get_semantic_model_dir(model_id: str = DEFAULT_SEMANTIC_MODEL_ID) -> Path:
    """Return the AppData directory storing ONNX files for `model_id`."""
    spec = SEMANTIC_MODEL_SPECS.get(model_id, SEMANTIC_MODEL_SPECS[DEFAULT_SEMANTIC_MODEL_ID])
    return get_app_data_dir() / "models" / str(spec["subdir"])


def _probe_model_files(model_id: str) -> dict[str, Any]:
    spec = SEMANTIC_MODEL_SPECS[model_id]
    model_dir = get_semantic_model_dir(model_id)
    files = spec["files"]
    img_model = model_dir / files[0][0]
    txt_model = model_dir / files[1][0]
    tok_file = model_dir / files[2][0]
    img_ok = img_model.is_file() and img_model.stat().st_size > 1024
    txt_ok = txt_model.is_file() and txt_model.stat().st_size > 1024
    tok_ok = tok_file.is_file() and tok_file.stat().st_size > 1024
    installed = img_ok and txt_ok and tok_ok
    size_mb: float | int = spec["approx_size_mb"]
    if img_ok or txt_ok or tok_ok:
        total = (
            (img_model.stat().st_size if img_ok else 0)
            + (txt_model.stat().st_size if txt_ok else 0)
            + (tok_file.stat().st_size if tok_ok else 0)
        )
        size_mb = max(1.0, round(total / (1024 * 1024), 1))
    return {
        "model_id": model_id,
        "spec": spec,
        "installed": installed,
        "img_ok": img_ok,
        "txt_ok": txt_ok,
        "tok_ok": tok_ok,
        "dir": model_dir,
        "size_mb": size_mb,
        "image_model_path": img_model if img_ok else None,
        "text_model_path": txt_model if txt_ok else None,
        "tokenizer_path": tok_file if tok_ok else None,
    }


def get_active_installed_model_id() -> str | None:
    """Return `'mobileclip2_s2'` if installed, else `'mobileclip_s1'` if legacy files exist, else None."""
    if _probe_model_files(DEFAULT_SEMANTIC_MODEL_ID)["installed"]:
        return DEFAULT_SEMANTIC_MODEL_ID
    if _probe_model_files(LEGACY_S1_MODEL_ID)["installed"]:
        return LEGACY_S1_MODEL_ID
    return None


SEMANTIC_ENABLED_KEY = "ai/semantic_enabled"


def is_semantic_enabled() -> bool:
    """Return True if the user has enabled Visual Search & Subjects (default True)."""
    try:
        from PySide6.QtCore import QSettings

        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        return bool(s.value(SEMANTIC_ENABLED_KEY, True, type=bool))
    except Exception:
        return True


def set_semantic_enabled(enabled: bool) -> None:
    """Enable or disable Visual Search & Subjects without deleting models or index."""
    try:
        from PySide6.QtCore import QSettings

        s = QSettings("EssentialsPhotoGallery", "EssentialsPhotoGallery")
        s.setValue(SEMANTIC_ENABLED_KEY, bool(enabled))
        s.sync()
    except Exception:
        pass


def get_semantic_addon_status() -> dict[str, Any]:
    """Probe installation status of MobileCLIP2-S2 and legacy MobileCLIP-S1 add-on files."""
    s2 = _probe_model_files(DEFAULT_SEMANTIC_MODEL_ID)
    s1 = _probe_model_files(LEGACY_S1_MODEL_ID)
    s2_installed = bool(s2["installed"])
    legacy_s1_installed = bool(s1["installed"])
    if s2_installed:
        active = s2
    elif legacy_s1_installed:
        active = s1
    else:
        active = s2

    active_id = str(active["model_id"]) if active["installed"] else None
    spec = active["spec"]
    return {
        "installed": bool(active["installed"]),
        "enabled": is_semantic_enabled(),
        "active_model_id": active_id,
        "s2_installed": s2_installed,
        "legacy_s1_installed": legacy_s1_installed,
        "upgrade_available": bool(legacy_s1_installed and not s2_installed),
        "model_display_name": str(spec["display_name"]),
        "model_ver": str(spec["model_ver"]),
        "image_encoder_installed": bool(active["img_ok"]),
        "text_encoder_installed": bool(active["txt_ok"] and active["tok_ok"]),
        "tokenizer_installed": bool(active["tok_ok"]),
        "dir": active["dir"],
        "size_mb": active["size_mb"],
        "upgrade_size_mb": SEMANTIC_ADDON_SIZE_MB,
        "image_model_path": active["image_model_path"],
        "text_model_path": active["text_model_path"],
        "tokenizer_path": active["tokenizer_path"],
    }


def download_semantic_models(
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
    timeout: float = 30.0,
    model_id: str = DEFAULT_SEMANTIC_MODEL_ID,
    *,
    status_cb: Callable[[str], None] | None = None,
    error_out: dict[str, str] | None = None,
) -> Path | None:
    """
    Download MobileCLIP2-S2 (or legacy MobileCLIP-S1) ONNX models to AppData with
    HTTP Range resume, live phase reporting, and atomic `.part` swap.
    """
    spec = SEMANTIC_MODEL_SPECS.get(model_id, SEMANTIC_MODEL_SPECS[DEFAULT_SEMANTIC_MODEL_ID])
    model_files = spec["files"]
    dest_dir = get_semantic_model_dir(str(spec["model_id"]))
    dest_dir.mkdir(parents=True, exist_ok=True)
    approx_sizes = [int(sz) for _, _, sz in model_files]
    n_files = len(model_files)
    cumulative_done = 0

    try:
        from src.utils.downloader import download_file_resumable

        for idx, (fname, url, _approx_sz) in enumerate(model_files):
            dest_file = dest_dir / fname
            rem_approx = sum(approx_sizes[idx + 1 :])
            if dest_file.is_file() and dest_file.stat().st_size > 1024:
                f_sz = int(dest_file.stat().st_size)
                cumulative_done += f_sz
                total_now = max(cumulative_done + rem_approx, cumulative_done)
                if status_cb is not None:
                    status_cb(f"({idx + 1}/{n_files}) {fname} ready")
                if progress_cb is not None:
                    progress_cb(cumulative_done, total_now)
                continue

            def _file_prog(
                done: int,
                file_tot: int,
                base: int = cumulative_done,
                f_idx: int = idx,
                rem: int = rem_approx,
            ) -> None:
                if progress_cb is not None:
                    est_cur = max(int(file_tot or 0), int(approx_sizes[f_idx]), int(done))
                    progress_cb(base + int(done), base + est_cur + rem)

            def _file_status(msg: str, step: int = idx + 1) -> None:
                if status_cb is not None:
                    status_cb(f"({step}/{n_files}) {msg}")

            download_file_resumable(
                url,
                dest_file,
                min_bytes=1024,
                timeout=timeout,
                progress_cb=_file_prog,
                status_cb=_file_status,
                cancel_cb=cancel_cb,
            )
            cumulative_done += int(dest_file.stat().st_size)
            if progress_cb is not None:
                progress_cb(cumulative_done, cumulative_done + rem_approx)
        if status_cb is not None:
            status_cb(f"{spec['display_name']} installed")
        return dest_dir
    except InterruptedError:
        if error_out is not None:
            error_out["cancelled"] = "1"
        logger.info("%s add-on download cancelled by user", spec["display_name"])
        return None
    except Exception as exc:
        if error_out is not None:
            error_out["message"] = str(exc)
        logger.warning("%s add-on download failed: %s", spec["display_name"], exc)
        return None


def uninstall_semantic_models(model_id: str | None = None) -> bool:
    """Remove downloaded ONNX model files from AppData (default: all installed versions)."""
    target_ids = (
        [model_id]
        if model_id in SEMANTIC_MODEL_SPECS
        else [DEFAULT_SEMANTIC_MODEL_ID, LEGACY_S1_MODEL_ID]
    )
    removed = False
    for mid in target_ids:
        spec = SEMANTIC_MODEL_SPECS[mid]
        dest_dir = get_semantic_model_dir(mid)
        for fname, _, _ in spec["files"]:
            for cand in (dest_dir / fname, dest_dir / f"{fname}.part"):
                if cand.exists():
                    try:
                        cand.unlink()
                        removed = True
                    except OSError:
                        pass
    return removed


def _l2_normalize_1d(vec: np.ndarray) -> np.ndarray:
    v = np.asarray(vec, dtype=np.float32).ravel()
    norm = float(np.linalg.norm(v))
    if norm > 1e-8:
        v = v / norm
    return v


_CLIP_TEMPLATE_PREFIXES: tuple[str, ...] = (
    "a photo",
    "photo of",
    "a picture",
    "picture of",
    "an image",
    "image of",
)


def format_clip_visual_prompt(prompt: str) -> str:
    """Wrap short (1-5 word) bare visual phrases in `'a photo of {query}'` for better CLIP separation."""
    clean = re.sub(r"\s+", " ", (prompt or "").strip())
    if not clean:
        return ""
    low = clean.lower()
    if any(low.startswith(pref) for pref in _CLIP_TEMPLATE_PREFIXES):
        return clean
    if len(clean.split(" ")) <= 5:
        return f"a photo of {clean}"
    return clean


def get_model_threshold_bounds(model_id: str | None = None) -> tuple[float, float, float]:
    """Return `(min_threshold, default_threshold, max_threshold)` calibrated for active or requested model."""
    eff_id = model_id or get_active_installed_model_id() or DEFAULT_SEMANTIC_MODEL_ID
    spec = SEMANTIC_MODEL_SPECS.get(eff_id, SEMANTIC_MODEL_SPECS[DEFAULT_SEMANTIC_MODEL_ID])
    return (
        float(spec.get("min_threshold", 0.16)),
        float(spec.get("default_threshold", 0.23)),
        float(spec.get("max_threshold", 0.34)),
    )


def fuse_semantic_and_fts_scores(
    fts_ids: Sequence[int],
    semantic_scored: Sequence[tuple[int, float]],
    *,
    k: int = 60,
    semantic_weight: float = 1.0,
    fts_weight: float = 1.35,
) -> list[int]:
    """
    Combine keyword/tag/OCR FTS5 results (`fts_ids` in rank order) and semantic
    cosine matches (`semantic_scored`) using Reciprocal Rank Fusion (RRF), boosting
    strong text/tag/caption matches and dual text+AI matches near the top.
    """
    scores: dict[int, float] = {}
    kk = max(1, int(k))
    fts_set = {int(mid) for mid in fts_ids}
    for rank, mid in enumerate(fts_ids):
        imid = int(mid)
        scores[imid] = scores.get(imid, 0.0) + float(fts_weight) / float(kk + rank + 1)

    ordered_sem = sorted(semantic_scored, key=lambda x: x[1], reverse=True)
    for rank, (mid, _sim) in enumerate(ordered_sem):
        imid = int(mid)
        bonus = 0.5 / float(kk + 1) if imid in fts_set else 0.0
        scores[imid] = scores.get(imid, 0.0) + float(semantic_weight) / float(kk + rank + 1) + bonus

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    return [mid for mid, _sc in ranked]


def score_visual_boolean_query(
    matrix: np.ndarray,
    pos_or_vectors: Sequence[Sequence[np.ndarray]] | Sequence[np.ndarray] | None,
    neg_vectors: Sequence[np.ndarray] | None = None,
    neg_floor: float | None = None,
    neg_weight: float = 0.75,
    neg_hard_threshold: float | None = None,
) -> np.ndarray:
    """
    Score an `(N, D)` L2-normalized embedding matrix against positive `OR` groups
    (combined via `AND`/minimum across groups) and optional negative concept vectors.
    """
    n_rows = int(matrix.shape[0])
    if n_rows == 0:
        return np.empty((0,), dtype=np.float32)

    groups: list[list[np.ndarray]] = []
    if pos_or_vectors:
        first = pos_or_vectors[0]  # type: ignore[index]
        if isinstance(first, np.ndarray):
            groups = [[_l2_normalize_1d(v) for v in pos_or_vectors]]  # type: ignore[arg-type]
        else:
            for grp in pos_or_vectors:
                normed = [_l2_normalize_1d(v) for v in grp]  # type: ignore[union-attr]
                if normed:
                    groups.append(normed)

    if groups:
        pos_scores: np.ndarray | None = None
        for grp in groups:
            grp_max: np.ndarray | None = None
            for vec in grp:
                if vec.size != matrix.shape[1]:
                    continue
                sims = matrix @ vec
                grp_max = sims if grp_max is None else np.maximum(grp_max, sims)
            if grp_max is not None:
                pos_scores = grp_max if pos_scores is None else np.minimum(pos_scores, grp_max)
        if pos_scores is None:
            pos_scores = np.zeros((n_rows,), dtype=np.float32)
    else:
        # Pure-negative visual query (e.g. "2025 NOT people")
        pos_scores = np.ones((n_rows,), dtype=np.float32)

    if neg_vectors:
        floor = float(neg_floor) if neg_floor is not None else float(get_model_threshold_bounds()[0])
        hard_cut = float(neg_hard_threshold) if neg_hard_threshold is not None else (floor + 0.03)
        max_neg: np.ndarray | None = None
        for nvec in neg_vectors:
            nv = _l2_normalize_1d(nvec)
            if nv.size != matrix.shape[1]:
                continue
            nsim = matrix @ nv
            max_neg = nsim if max_neg is None else np.maximum(max_neg, nsim)
        if max_neg is not None:
            penalty = float(neg_weight) * np.maximum(0.0, max_neg - floor)
            pos_scores = pos_scores - penalty
            pos_scores = np.where(max_neg >= hard_cut, -1.0, pos_scores)

    return pos_scores.astype(np.float32, copy=False)


class SemanticVectorRepository:
    """
    Thread-safe repository managing `semantic_vectors.db` separately from `catalog.db`.
    Stores compact L2-normalized float16 embeddings (~1 KB/photo) and keeps a lazy
    in-memory float32 matrix cache for < 5 ms vector similarity queries across 100k+ photos.
    """

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._local = threading.local()
        self._all_connections: list[sqlite3.Connection] = []
        self._matrix_cache: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self._init_schema()

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(str(self.db_path), timeout=5.0, check_same_thread=False)
            c.execute("PRAGMA journal_mode = WAL;")
            c.execute("PRAGMA synchronous = NORMAL;")
            c.execute("PRAGMA busy_timeout = 5000;")
            self._local.conn = c
            self._all_connections.append(c)
        return c

    def _init_schema(self) -> None:
        with self._lock:
            c = self._conn()
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS semantic_vectors (
                    media_id INTEGER PRIMARY KEY,
                    mtime INTEGER NOT NULL,
                    model_ver TEXT NOT NULL,
                    dim INTEGER NOT NULL,
                    vec_fp16 BLOB NOT NULL
                );
                """
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS subject_vectors (
                    subject_key TEXT NOT NULL,
                    model_ver TEXT NOT NULL,
                    vec_fp16 BLOB NOT NULL,
                    PRIMARY KEY (subject_key, model_ver)
                );
                """
            )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_sem_model ON semantic_vectors(model_ver);"
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS semantic_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            row_mid = c.execute(
                "SELECT value FROM semantic_meta WHERE key = 'model_id';"
            ).fetchone()
            if row_mid is None:
                # Preserve existing legacy S1 vectors on open unless upgraded cleanly
                has_s1 = c.execute(
                    "SELECT 1 FROM semantic_vectors WHERE model_ver = ? LIMIT 1;",
                    (str(SEMANTIC_MODEL_SPECS[LEGACY_S1_MODEL_ID]["model_ver"]),),
                ).fetchone()
                initial_mid = LEGACY_S1_MODEL_ID if has_s1 is not None else DEFAULT_SEMANTIC_MODEL_ID
                c.execute(
                    "INSERT OR IGNORE INTO semantic_meta(key, value) VALUES ('model_id', ?);",
                    (initial_mid,),
                )
            c.execute(
                "INSERT OR IGNORE INTO semantic_meta(key, value) VALUES ('embedding_dim', ?);",
                (str(EMBED_DIM),),
            )
            c.commit()

    def get_stored_model_id(self) -> str | None:
        """Return stamped model_id from semantic_meta (e.g. 'mobileclip2_s2' or 'mobileclip_s1')."""
        with self._lock:
            row = self._conn().execute(
                "SELECT value FROM semantic_meta WHERE key = 'model_id';"
            ).fetchone()
            return str(row[0]) if row else None

    def is_model_compatible(self, expected_model_id: str) -> bool:
        """Check whether stored vectors match expected_model_id."""
        stored = self.get_stored_model_id()
        if not stored:
            return False
        return stored.strip().lower() == str(expected_model_id or "").strip().lower()

    def reset_for_model_upgrade(
        self,
        new_model_id: str = DEFAULT_SEMANTIC_MODEL_ID,
        *,
        embedding_dim: int = EMBED_DIM,
    ) -> None:
        """Atomically clear stale vectors & subjects and stamp new `model_id`."""
        with self._lock:
            c = self._conn()
            c.execute("DELETE FROM semantic_vectors;")
            c.execute("DELETE FROM subject_vectors;")
            c.execute(
                "INSERT OR REPLACE INTO semantic_meta(key, value) VALUES ('model_id', ?);",
                (str(new_model_id),),
            )
            c.execute(
                "INSERT OR REPLACE INTO semantic_meta(key, value) VALUES ('embedding_dim', ?);",
                (str(int(embedding_dim)),),
            )
            c.commit()
            self._matrix_cache.clear()

    def resolve_model_ver(
        self,
        model_ver: str | None = None,
        *,
        table: str = "semantic_vectors",
    ) -> str:
        """
        Resolve active vector `model_ver` without mixing S1 and S2 vector spaces.
        Respects explicit `model_ver`; otherwise uses installed model's version or
        the sole stored `model_ver` present in the DB.
        """
        if model_ver:
            return str(model_ver)
        active_id = get_active_installed_model_id()
        preferred_ver = (
            str(SEMANTIC_MODEL_SPECS[active_id]["model_ver"])
            if active_id in SEMANTIC_MODEL_SPECS
            else MODEL_VERSION_ID
        )
        with self._lock:
            c = self._conn()
            has_sem = c.execute(
                "SELECT 1 FROM semantic_vectors WHERE model_ver = ? LIMIT 1;",
                (preferred_ver,),
            ).fetchone()
            if has_sem is not None:
                if table == "subject_vectors":
                    has_subj = c.execute(
                        "SELECT 1 FROM subject_vectors WHERE model_ver = ? LIMIT 1;",
                        (preferred_ver,),
                    ).fetchone()
                    if has_subj is not None:
                        return preferred_ver
                else:
                    return preferred_ver
            distinct_sem = [
                str(r[0])
                for r in c.execute("SELECT DISTINCT model_ver FROM semantic_vectors;").fetchall()
                if r and r[0]
            ]
            if len(distinct_sem) == 1:
                sem_v = distinct_sem[0]
                if table == "subject_vectors":
                    has_subj_sem = c.execute(
                        "SELECT 1 FROM subject_vectors WHERE model_ver = ? LIMIT 1;",
                        (sem_v,),
                    ).fetchone()
                    if has_subj_sem is not None:
                        return sem_v
                else:
                    return sem_v
            if table == "subject_vectors":
                distinct_sub = [
                    str(r[0])
                    for r in c.execute("SELECT DISTINCT model_ver FROM subject_vectors;").fetchall()
                    if r and r[0]
                ]
                if len(distinct_sub) == 1:
                    return distinct_sub[0]
            return preferred_ver

    def upsert_vectors_batch(
        self,
        rows: Sequence[tuple[int, int, str, np.ndarray]],
    ) -> None:
        """Persist `[(media_id, mtime, model_ver, vec)]` as normalized float16 BLOBs."""
        if not rows:
            return
        payload: list[tuple[int, int, str, int, bytes]] = []
        touched_models: set[str] = set()
        for mid, mtime, mver, vec in rows:
            normed = _l2_normalize_1d(vec)
            fp16 = normed.astype(np.float16).tobytes()
            payload.append((int(mid), int(mtime), str(mver), int(normed.size), fp16))
            touched_models.add(str(mver))

        with self._lock:
            c = self._conn()
            c.executemany(
                """
                INSERT INTO semantic_vectors(media_id, mtime, model_ver, dim, vec_fp16)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    mtime = excluded.mtime,
                    model_ver = excluded.model_ver,
                    dim = excluded.dim,
                    vec_fp16 = excluded.vec_fp16;
                """,
                payload,
            )
            c.execute(
                "INSERT OR IGNORE INTO semantic_meta(key, value) VALUES ('model_id', ?);",
                (DEFAULT_MODEL_ID,),
            )
            c.execute(
                "INSERT OR IGNORE INTO semantic_meta(key, value) VALUES ('embedding_dim', ?);",
                (str(int(payload[0][3])),),
            )
            c.commit()
            for mv in touched_models:
                self._matrix_cache.pop(mv, None)

    def get_indexed_mtimes(
        self,
        media_ids: Sequence[int] | None = None,
        *,
        model_ver: str | None = None,
    ) -> dict[int, int]:
        """Return `{media_id: mtime}` already indexed under `model_ver`."""
        eff_ver = self.resolve_model_ver(model_ver)
        with self._lock:
            c = self._conn()
            out: dict[int, int] = {}
            if media_ids is None:
                rows = c.execute(
                    "SELECT media_id, mtime FROM semantic_vectors WHERE model_ver = ?;",
                    (eff_ver,),
                ).fetchall()
                for mid, mt in rows:
                    out[int(mid)] = int(mt)
                return out
            ids = [int(m) for m in media_ids]
            for i in range(0, len(ids), 900):
                chunk = ids[i : i + 900]
                ph = ",".join("?" for _ in chunk)
                rows = c.execute(
                    f"SELECT media_id, mtime FROM semantic_vectors WHERE model_ver = ? AND media_id IN ({ph});",
                    [eff_ver, *chunk],
                ).fetchall()
                for mid, mt in rows:
                    out[int(mid)] = int(mt)
            return out

    def delete_vectors(self, media_ids: Sequence[int]) -> int:
        if not media_ids:
            return 0
        ids = [int(m) for m in media_ids]
        deleted = 0
        with self._lock:
            c = self._conn()
            for i in range(0, len(ids), 900):
                chunk = ids[i : i + 900]
                ph = ",".join("?" for _ in chunk)
                cur = c.execute(f"DELETE FROM semantic_vectors WHERE media_id IN ({ph});", chunk)
                if cur.rowcount and cur.rowcount > 0:
                    deleted += int(cur.rowcount)
            c.commit()
            self._matrix_cache.clear()
        return deleted

    def clear_all(self) -> None:
        """Delete all persisted semantic and subject embeddings and invalidate cache."""
        with self._lock:
            c = self._conn()
            c.execute("DELETE FROM semantic_vectors;")
            c.execute("DELETE FROM subject_vectors;")
            c.commit()
            self._matrix_cache.clear()

    def count_indexed(self, *, model_ver: str | None = None) -> int:
        eff_ver = self.resolve_model_ver(model_ver)
        with self._lock:
            c = self._conn()
            row = c.execute(
                "SELECT COUNT(*) FROM semantic_vectors WHERE model_ver = ?;",
                (eff_ver,),
            ).fetchone()
            return int(row[0]) if row else 0

    def put_subject_vectors(
        self,
        mapping: dict[str, np.ndarray],
        *,
        model_ver: str | None = None,
    ) -> None:
        if not mapping:
            return
        eff_ver = self.resolve_model_ver(model_ver, table="subject_vectors")
        payload = [
            (str(key), eff_ver, _l2_normalize_1d(vec).astype(np.float16).tobytes())
            for key, vec in mapping.items()
        ]
        with self._lock:
            c = self._conn()
            c.executemany(
                """
                INSERT INTO subject_vectors(subject_key, model_ver, vec_fp16)
                VALUES (?, ?, ?)
                ON CONFLICT(subject_key, model_ver) DO UPDATE SET
                    vec_fp16 = excluded.vec_fp16;
                """,
                payload,
            )
            c.commit()

    def get_subject_vectors(
        self, *, model_ver: str | None = None
    ) -> dict[str, np.ndarray]:
        eff_ver = self.resolve_model_ver(model_ver, table="subject_vectors")
        with self._lock:
            c = self._conn()
            rows = c.execute(
                "SELECT subject_key, vec_fp16 FROM subject_vectors WHERE model_ver = ?;",
                (eff_ver,),
            ).fetchall()
        out: dict[str, np.ndarray] = {}
        for key, blob in rows:
            vec = np.frombuffer(bytes(blob), dtype=np.float16).astype(np.float32)
            out[str(key)] = _l2_normalize_1d(vec)
        return out

    def load_matrix(
        self, *, model_ver: str | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return `(media_ids_int64, l2_normalized_float32_matrix)` from cache or DB."""
        eff_ver = self.resolve_model_ver(model_ver)
        with self._lock:
            cached = self._matrix_cache.get(eff_ver)
            if cached is not None:
                return cached
            c = self._conn()
            rows = c.execute(
                "SELECT media_id, dim, vec_fp16 FROM semantic_vectors WHERE model_ver = ? ORDER BY media_id ASC;",
                (eff_ver,),
            ).fetchall()
            if not rows:
                empty = (np.empty((0,), dtype=np.int64), np.empty((0, EMBED_DIM), dtype=np.float32))
                self._matrix_cache[eff_ver] = empty
                return empty
            dim = int(rows[0][1] or EMBED_DIM)
            expected_bytes = dim * 2
            valid_ids: list[int] = []
            valid_blobs: list[bytes] = []
            for mid, rdim, blob in rows:
                if int(rdim) == dim and blob is not None and len(blob) == expected_bytes:
                    valid_ids.append(int(mid))
                    valid_blobs.append(blob)
            if not valid_blobs:
                empty = (np.empty((0,), dtype=np.int64), np.empty((0, dim), dtype=np.float32))
                self._matrix_cache[eff_ver] = empty
                return empty
            raw = b"".join(valid_blobs)
            mat = np.frombuffer(raw, dtype=np.float16).reshape(len(valid_ids), dim).astype(np.float32)
            norms = np.linalg.norm(mat, axis=1, keepdims=True)
            np.maximum(norms, 1e-8, out=norms)
            mat /= norms
            pair = (np.array(valid_ids, dtype=np.int64), mat)
            self._matrix_cache[eff_ver] = pair
            return pair

    def close_thread_connection(self) -> None:
        with self._lock:
            c = getattr(self._local, "conn", None)
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
                self._local.conn = None
                try:
                    self._all_connections.remove(c)
                except ValueError:
                    pass

    def close(self) -> None:
        with self._lock:
            conns = list(self._all_connections)
            self._all_connections.clear()
            self._local = threading.local()
        for c in conns:
            try:
                c.close()
            except Exception:
                pass


def preprocess_image_bytes_for_clip(
    img_bytes: bytes,
    target_h: int = 256,
    target_w: int = 256,
) -> np.ndarray | None:
    """
    Preprocess image bytes per MobileCLIP2-S2 `preprocessor_config.json`:
    bilinear shortest-edge resize to 256, center-crop to 256x256, RGB float32 in [0.0, 1.0],
    transposed to NCHW `(1, 3, target_h, target_w)` with no ImageNet mean/std subtraction.
    """
    if not img_bytes:
        return None
    import cv2

    arr = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if arr is None or arr.size == 0:
        return None
    h, w = arr.shape[:2]
    if h <= 0 or w <= 0:
        return None
    scale = max(float(target_w) / float(w), float(target_h) / float(h))
    new_w = max(target_w, int(round(w * scale)))
    new_h = max(target_h, int(round(h * scale)))
    resized = cv2.resize(arr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    y0 = max(0, (new_h - target_h) // 2)
    x0 = max(0, (new_w - target_w) // 2)
    cropped = resized[y0 : y0 + target_h, x0 : x0 + target_w]
    rgb = cropped[:, :, ::-1].astype(np.float32) * (1.0 / 255.0)
    return np.transpose(rgb, (2, 0, 1))[None, ...].astype(np.float32)


class SemanticEngine:
    """
    Lazy ONNX Runtime wrapper + fast NumPy vector matcher for MobileCLIP2-S2 embeddings
    (with seamless legacy MobileCLIP-S1 read support until upgraded).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._img_sess: Any = None
        self._txt_sess: Any = None
        self._tokenizer: _ClipBpeTokenizer | None = None

    @staticmethod
    def is_available() -> bool:
        if not is_semantic_enabled():
            return False
        return bool(get_semantic_addon_status().get("installed", False))

    @staticmethod
    def active_model_id() -> str | None:
        return get_active_installed_model_id()

    @staticmethod
    def active_model_ver() -> str:
        mid = get_active_installed_model_id()
        if mid in SEMANTIC_MODEL_SPECS:
            return str(SEMANTIC_MODEL_SPECS[mid]["model_ver"])
        return MODEL_VERSION_ID

    def reload(self) -> None:
        """Drop cached ONNX Runtime sessions and tokenizer after model install/upgrade."""
        with self._lock:
            self._img_sess = None
            self._txt_sess = None
            self._tokenizer = None

    def _ensure_tokenizer(self) -> _ClipBpeTokenizer | None:
        if self._tokenizer is not None:
            return self._tokenizer
        with self._lock:
            if self._tokenizer is not None:
                return self._tokenizer
            tok_p = get_semantic_addon_status().get("tokenizer_path")
            if not tok_p:
                return None
            try:
                self._tokenizer = _ClipBpeTokenizer(tok_p)
            except Exception as exc:
                logger.warning("Failed to load MobileCLIP tokenizer.json: %s", exc)
                self._tokenizer = None
            return self._tokenizer

    def _ensure_image_session(self) -> Any:
        if self._img_sess is not None:
            return self._img_sess
        with self._lock:
            if self._img_sess is not None:
                return self._img_sess
            st = get_semantic_addon_status()
            img_p = st.get("image_model_path")
            if not img_p:
                return None
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.inter_op_num_threads = 1
                opts.intra_op_num_threads = max(1, min(2, (os.cpu_count() or 2) // 2))
                self._img_sess = ort.InferenceSession(
                    str(img_p), sess_options=opts, providers=["CPUExecutionProvider"]
                )
            except Exception as exc:
                logger.warning("Failed to load MobileCLIP image ONNX model: %s", exc)
                self._img_sess = None
            return self._img_sess

    def _ensure_text_session(self) -> Any:
        if self._txt_sess is not None:
            return self._txt_sess
        with self._lock:
            if self._txt_sess is not None:
                return self._txt_sess
            st = get_semantic_addon_status()
            txt_p = st.get("text_model_path")
            if not txt_p:
                return None
            try:
                import onnxruntime as ort

                opts = ort.SessionOptions()
                opts.inter_op_num_threads = 1
                opts.intra_op_num_threads = max(1, min(2, (os.cpu_count() or 2) // 2))
                self._txt_sess = ort.InferenceSession(
                    str(txt_p), sess_options=opts, providers=["CPUExecutionProvider"]
                )
            except Exception as exc:
                logger.warning("Failed to load MobileCLIP text ONNX model: %s", exc)
                self._txt_sess = None
            return self._txt_sess

    def encode_image_bytes(self, webp_or_img_bytes: bytes) -> np.ndarray | None:
        """Preprocess image bytes per MobileCLIP2-S2 config and encode into an L2-normalized 512-d vector."""
        if not webp_or_img_bytes:
            return None
        sess = self._ensure_image_session()
        if sess is None:
            return None
        try:
            inp = sess.get_inputs()[0]
            shape = getattr(inp, "shape", [1, 3, 256, 256])
            target_h = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) and shape[2] > 0 else 256
            target_w = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) and shape[3] > 0 else 256
            chw = preprocess_image_bytes_for_clip(webp_or_img_bytes, target_h, target_w)
            if chw is None:
                return None
            if "float16" in str(getattr(inp, "type", "")).lower():
                chw = chw.astype(np.float16)
            outs = sess.run(None, {inp.name: chw})
            emb = _select_embedding_output(sess, outs, "image_embeds")
            return _l2_normalize_1d(emb[0] if emb.ndim >= 2 else emb)
        except Exception as exc:
            logger.debug("Semantic image encoding failed: %s", exc)
            return None

    def encode_text(self, prompt: str, *, apply_template: bool = True) -> np.ndarray | None:
        """Encode a natural-language query via optional CLIP templating + BPE tokenizer + ONNX text encoder."""
        clean = format_clip_visual_prompt(prompt) if apply_template else (prompt or "").strip()
        if not clean:
            return None
        tok = self._ensure_tokenizer()
        sess = self._ensure_text_session()
        if tok is None or sess is None:
            return None
        try:
            inps = sess.get_inputs()
            ids_inp = next(
                (ip for ip in inps if "input" in str(getattr(ip, "name", "")).lower()),
                inps[0],
            )
            ctx = (
                int(ids_inp.shape[1])
                if len(getattr(ids_inp, "shape", ())) >= 2 and isinstance(ids_inp.shape[1], int)
                else 77
            )
            input_ids, attention_mask = tok.encode(clean, context_len=ctx)
            feeds: dict[str, Any] = {}
            for idx, ip in enumerate(inps):
                lname = str(getattr(ip, "name", "")).lower()
                if "mask" in lname:
                    feeds[ip.name] = attention_mask
                elif "input_ids" in lname or "input" in lname or idx == 0:
                    feeds[ip.name] = input_ids
            outs = sess.run(None, feeds)
            emb = _select_embedding_output(sess, outs, "text_embeds")
            return _l2_normalize_1d(emb[0] if emb.ndim >= 2 else emb)
        except Exception as exc:
            logger.debug("Semantic text encoding failed: %s", exc)
            return None

    def encode_texts_batch(
        self,
        prompts: Sequence[str],
        *,
        apply_template: bool = True,
        batch_size: int = 16,
        cancel_cb: Callable[[], bool] | None = None,
    ) -> list[np.ndarray | None]:
        """Encode multiple prompts in mini-batches with safe per-item fallback."""
        cleaned = [
            (format_clip_visual_prompt(p) if apply_template else (p or "").strip())
            for p in prompts
        ]
        results: list[np.ndarray | None] = [None] * len(cleaned)
        non_empty = [(i, txt) for i, txt in enumerate(cleaned) if txt]
        if not non_empty:
            return results
        tok = self._ensure_tokenizer()
        sess = self._ensure_text_session()
        if tok is None or sess is None:
            return results

        try:
            inps = sess.get_inputs()
            ids_inp = next(
                (ip for ip in inps if "input" in str(getattr(ip, "name", "")).lower()),
                inps[0],
            )
            ctx = (
                int(ids_inp.shape[1])
                if len(getattr(ids_inp, "shape", ())) >= 2 and isinstance(ids_inp.shape[1], int)
                else 77
            )
            step = max(1, int(batch_size))
            for start in range(0, len(non_empty), step):
                if cancel_cb is not None and cancel_cb():
                    break
                chunk = non_empty[start : start + step]
                encoded = [tok.encode(txt, context_len=ctx) for _, txt in chunk]
                ids_batch = np.concatenate([pair[0] for pair in encoded], axis=0)
                mask_batch = np.concatenate([pair[1] for pair in encoded], axis=0)
                feeds: dict[str, Any] = {}
                for idx, ip in enumerate(inps):
                    lname = str(getattr(ip, "name", "")).lower()
                    if "mask" in lname:
                        feeds[ip.name] = mask_batch
                    elif "input_ids" in lname or "input" in lname or idx == 0:
                        feeds[ip.name] = ids_batch
                try:
                    outs = sess.run(None, feeds)
                    emb = _select_embedding_output(sess, outs, "text_embeds")
                    if emb.ndim >= 2 and emb.shape[0] == len(chunk):
                        for row_i, (orig_idx, _) in enumerate(chunk):
                            results[orig_idx] = _l2_normalize_1d(emb[row_i])
                        continue
                except Exception:
                    pass
                # Static-batch=1 fallback
                for orig_idx, txt in chunk:
                    if cancel_cb is not None and cancel_cb():
                        break
                    results[orig_idx] = self.encode_text(txt, apply_template=False)
        except Exception as exc:
            logger.debug("Batch semantic text encoding failed: %s", exc)
        return results

    def encode_text_ensemble(self, query: str) -> np.ndarray | None:
        """
        Batch-encode 3 lightweight CLIP prompt templates (`a photo of ...`,
        `a photograph of ...`, raw query) and return their L2-normalized average.
        """
        q = (query or "").strip()
        if not q:
            return None
        low = q.lower()
        if low.startswith(("a photo", "a photograph", "picture of", "image of")):
            return self.encode_text(q, apply_template=False)
        templates = [f"a photo of {q}", f"a photograph of {q}", q]
        vecs = self.encode_texts_batch(templates, apply_template=False, batch_size=3)
        valid = [_l2_normalize_1d(v) for v in vecs if v is not None]
        if not valid:
            return None
        avg = sum(valid) / float(len(valid))
        return _l2_normalize_1d(avg)

    def ensure_subject_vectors(
        self,
        repo: SemanticVectorRepository,
        *,
        keys: list[str] | tuple[str, ...] | None = None,
        model_ver: str | None = None,
        cancel_cb: Callable[[], bool] | None = None,
    ) -> dict[str, np.ndarray]:
        """
        Ensure requested subject concept text vectors (default: all built-in + custom presets)
        are persisted in `semantic_vectors.db`. Safe to run off the main GUI thread.
        """
        eff_ver = model_ver or self.active_model_ver()
        presets = (
            [p for k in keys if (p := get_preset_by_key(str(k))) is not None]
            if keys is not None
            else get_all_subject_presets()
        )
        existing = repo.get_subject_vectors(model_ver=eff_ver)
        needed = [p for p in presets if p.key not in existing]
        if not needed or not self.is_available():
            return existing

        flat_prompts: list[str] = []
        slices: list[tuple[str, int, int]] = []
        for p in needed:
            s_idx = len(flat_prompts)
            flat_prompts.extend(p.prompts)
            slices.append((p.key, s_idx, len(flat_prompts)))

        encoded = self.encode_texts_batch(
            flat_prompts, apply_template=False, batch_size=16, cancel_cb=cancel_cb
        )
        if cancel_cb is not None and cancel_cb():
            return existing
        computed: dict[str, np.ndarray] = {}
        for key, s_idx, e_idx in slices:
            valid_v = [v for v in encoded[s_idx:e_idx] if v is not None]
            if valid_v:
                computed[key] = sum(valid_v) / float(len(valid_v))
        if computed:
            repo.put_subject_vectors(computed, model_ver=eff_ver)
            return repo.get_subject_vectors(model_ver=eff_ver)
        return existing

    @staticmethod
    def query_by_vector(
        repo: SemanticVectorRepository,
        query_vec: np.ndarray,
        *,
        threshold: float = 0.14,
        limit: int = 500,
        scope_ids: set[int] | None = None,
        model_ver: str | None = None,
    ) -> list[tuple[int, float]]:
        """Score all indexed embeddings against `query_vec` in < 5 ms via matrix multiply."""
        media_ids, mat = repo.load_matrix(model_ver=model_ver)
        if mat.shape[0] == 0:
            return []
        q = _l2_normalize_1d(query_vec)
        if q.size != mat.shape[1]:
            return []
        sims = mat @ q
        idx_mask = np.where(sims >= float(threshold))[0]
        if idx_mask.size == 0:
            return []
        cand_scores = sims[idx_mask]
        order = np.argsort(-cand_scores)
        results: list[tuple[int, float]] = []
        for pos in order:
            orig_i = int(idx_mask[int(pos)])
            mid = int(media_ids[orig_i])
            if scope_ids is not None and mid not in scope_ids:
                continue
            results.append((mid, float(sims[orig_i])))
            if len(results) >= int(limit):
                break
        return results

    @staticmethod
    def query_boolean_vectors(
        repo: SemanticVectorRepository,
        pos_or_vectors: Sequence[Sequence[np.ndarray]] | Sequence[np.ndarray] | None,
        *,
        neg_vectors: Sequence[np.ndarray] | None = None,
        threshold: float = 0.14,
        neg_floor: float | None = None,
        limit: int = 500,
        scope_ids: set[int] | None = None,
        model_ver: str | None = None,
    ) -> list[tuple[int, float]]:
        """Score indexed embeddings against visual OR/NOT boolean vector groups."""
        media_ids, mat = repo.load_matrix(model_ver=model_ver)
        if mat.shape[0] == 0:
            return []
        sims = score_visual_boolean_query(
            mat,
            pos_or_vectors,
            neg_vectors=neg_vectors,
            neg_floor=neg_floor,
        )
        eff_thr = float(threshold) if pos_or_vectors else 0.0
        idx_mask = np.where(sims >= eff_thr)[0]
        if idx_mask.size == 0:
            return []
        cand_scores = sims[idx_mask]
        order = np.argsort(-cand_scores)
        results: list[tuple[int, float]] = []
        for pos in order:
            orig_i = int(idx_mask[int(pos)])
            mid = int(media_ids[orig_i])
            if scope_ids is not None and mid not in scope_ids:
                continue
            results.append((mid, float(sims[orig_i])))
            if len(results) >= int(limit):
                break
        return results

    @staticmethod
    def compute_subject_counts(
        repo: SemanticVectorRepository,
        subject_vectors: dict[str, np.ndarray],
        *,
        thresholds: dict[str, float] | None = None,
        default_threshold: float = 0.14,
        scope_ids: set[int] | None = None,
        model_ver: str | None = None,
    ) -> dict[str, int]:
        """Compute calibrated per-subject counts in one batched matrix multiply."""
        media_ids, mat = repo.load_matrix(model_ver=model_ver)
        counts: dict[str, int] = {k: 0 for k in subject_vectors}
        if mat.shape[0] == 0 or not subject_vectors:
            return counts
        if scope_ids is not None:
            if not scope_ids:
                return counts
            row_mask = np.fromiter((int(mid) in scope_ids for mid in media_ids), dtype=bool, count=len(media_ids))
            if not np.any(row_mask):
                return counts
            mat = mat[row_mask]
        keys = [k for k, v in subject_vectors.items() if v.size == mat.shape[1]]
        if not keys:
            return counts
        subj_mat = np.vstack([_l2_normalize_1d(subject_vectors[k]) for k in keys])
        # sims: (N_photos, N_subjects)
        sims = mat @ subj_mat.T
        thr_map = thresholds or {p.key: p.threshold for p in get_all_subject_presets()}
        for j, k in enumerate(keys):
            thr = float(thr_map.get(k, default_threshold))
            counts[k] = int(np.count_nonzero(sims[:, j] >= thr))
        return counts


def get_semantic_doc_screenshot_ids(
    sem_engine: Any,
    sem_repo: Any,
    *,
    limit: int = 5000,
    split: bool = False,
) -> tuple[int, ...] | dict[str, set[int]]:
    """Convenience re-export of split Layer 3 CLIP document vs. screenshot matching."""
    from src.core.screenshot_detector import get_semantic_doc_screenshot_ids as _get_ids

    return _get_ids(sem_engine, sem_repo, limit=limit, split=split)
