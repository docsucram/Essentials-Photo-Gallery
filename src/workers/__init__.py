"""Background workers, caches, and XMP synchronization daemon for Essentials Photo Gallery."""

from src.workers.scanner_thumb_worker import (
    CancellationFlag,
    FolderSyncWorker,
    FolderSyncWorkerSignals,
    LruCache,
    ThumbnailDecodeWorker,
    ThumbnailDecodeWorkerSignals,
    create_filmstrip_for_qimage,
    extract_media_metadata,
)
from src.workers.xmp_sync_worker import (
    MetadataSyncDaemon,
    read_xmp_from_file,
    write_metadata_lossless,
)


def __getattr__(name: str):
    """Defer importing heavy OpenCV/InsightFace/skimage-backed face_worker until accessed."""
    if name in ("FaceDetectionWorker", "FaceWorkerSignals"):
        from src.workers.face_worker import FaceDetectionWorker, FaceWorkerSignals

        return FaceDetectionWorker if name == "FaceDetectionWorker" else FaceWorkerSignals
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "CancellationFlag",
    "FaceDetectionWorker",
    "FaceWorkerSignals",
    "FolderSyncWorker",
    "FolderSyncWorkerSignals",
    "LruCache",
    "MetadataSyncDaemon",
    "ThumbnailDecodeWorker",
    "ThumbnailDecodeWorkerSignals",
    "create_filmstrip_for_qimage",
    "extract_media_metadata",
    "read_xmp_from_file",
    "write_metadata_lossless",
]
