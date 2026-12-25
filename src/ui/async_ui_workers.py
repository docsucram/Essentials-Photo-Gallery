"""
Lightweight background QRunnable workers to keep Navigation Pane Smart Album
counts and large multi-selection Right Tag Dock summaries off the GUI thread.
"""

from __future__ import annotations

import os
import threading
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

from src.db.connection import DualDatabaseEngine
from src.db.repository import CatalogRepository


class SmartAlbumCountsSignals(QObject):
    """Signals emitted by SmartAlbumCountsWorker."""

    ready = Signal(int, list)  # generation, list[dict]
    finished = Signal()


class SmartAlbumCountsWorker(QRunnable):
    """Computes Smart Album match counts on a worker thread."""

    def __init__(self, engine: DualDatabaseEngine, generation: int) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.generation = int(generation)
        self.signals = SmartAlbumCountsSignals()

    @Slot()
    def run(self) -> None:
        try:
            repo = CatalogRepository(self.engine)
            smart_albums = repo.get_smart_albums_with_counts()
            self.signals.ready.emit(self.generation, smart_albums)
        except Exception:
            pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


class LibraryMaintenanceCountsSignals(QObject):
    """Signals emitted by LibraryMaintenanceCountsWorker."""

    ready = Signal(int, list)  # generation, list[dict]
    finished = Signal()


class LibraryMaintenanceCountsWorker(QRunnable):
    """Computes built-in Library Maintenance Smart Album counts on a worker thread."""

    def __init__(self, engine: DualDatabaseEngine, generation: int) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.generation = int(generation)
        self.signals = LibraryMaintenanceCountsSignals()

    @Slot()
    def run(self) -> None:
        try:
            repo = CatalogRepository(self.engine)
            summaries = repo.get_library_maintenance_summaries()
            self.signals.ready.emit(self.generation, list(summaries or []))
        except Exception:
            pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


class SelectionSummarySignals(QObject):
    """Signals emitted by SelectionSummaryWorker."""

    ready = Signal(int, list, dict)  # generation, media_ids, summary_dict
    finished = Signal()


class SelectionSummaryWorker(QRunnable):
    """Computes multi-selection metadata summary off the GUI thread."""

    def __init__(
        self, engine: DualDatabaseEngine, media_ids: list[int], generation: int
    ) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self.engine = engine
        self.media_ids = list(media_ids)
        self.generation = int(generation)
        self.signals = SelectionSummarySignals()

    @Slot()
    def run(self) -> None:
        try:
            repo = CatalogRepository(self.engine)
            summary = repo.get_selection_summary(self.media_ids)
            self.signals.ready.emit(self.generation, self.media_ids, summary)
        except Exception:
            pass
        finally:
            if threading.current_thread() is not threading.main_thread():
                try:
                    self.engine.close_thread_connections()
                except Exception:
                    pass
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


def bind_selection_summary_async(mw: Any, media_ids: list[int]) -> None:
    """
    Bind selection summary onto `mw.right_tag_dock`. Uses synchronous summary for
    <= 200 items (or tests) and non-blocking worker dispatch above 200 items.
    """
    gen = getattr(mw, "_sel_summary_gen", 0) + 1
    mw._sel_summary_gen = gen
    if len(media_ids) <= 200 or "PYTEST_CURRENT_TEST" in os.environ:
        summary = mw.catalog_repo.get_selection_summary(media_ids)
        mw.right_tag_dock.bind_selection(media_ids, summary)
        return

    mw.right_tag_dock.bind_selection(
        media_ids,
        {"count": len(media_ids), "tags": [], "people": [], "multiple_folders": True},
    )
    w = SelectionSummaryWorker(mw.engine, media_ids, gen)
    mw._retain_pool_worker(w)
    w.signals.ready.connect(
        lambda g, ids, s: mw.right_tag_dock.bind_selection(ids, s)
        if g == getattr(mw, "_sel_summary_gen", 0)
        else None,
        Qt.ConnectionType.QueuedConnection,
    )
    w.signals.finished.connect(
        lambda wk=w: mw._release_pool_worker(wk),
        Qt.ConnectionType.QueuedConnection,
    )
    QThreadPool.globalInstance().start(w)
