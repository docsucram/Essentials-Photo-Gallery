"""
Non-destructive Google Picasa 3 Heritage Importer (.picasa.ini & contacts.xml).
Supports dry-run scanning and selective import of:
- Starred photos (`star=yes` -> `media.is_favourite = 1`)
- Captions (`caption=` / `description=`)
- Keywords / Tags (`keywords=`)
- Face regions (`faces=rect64(...),contact_id` + `[Contacts2]` / `contacts.xml`)
- Virtual albums (`[.album:...]` + `albums=`)
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from src.db.repository import CatalogRepository
from src.utils.paths import is_cloud_only_file

_RECT64_FACE_RE = re.compile(r"rect64\(([0-9a-fA-F]{1,16})\),([^;]+)")
_IGNORED_FACE_CID = "ffffffffffffffff"
_IGNORED_DIR_NAMES = {
    ".picasaoriginals",
    "picasaoriginals",
    ".originalfiles",
    "originalfiles",
    ".git",
    "__pycache__",
    "$recycle.bin",
    "system volume information",
}


@dataclass
class PicasaFaceEntry:
    person_name: str
    rect_x: float
    rect_y: float
    rect_w: float
    rect_h: float


@dataclass
class PicasaMediaEntry:
    folder_path: Path
    filename: str
    starred: bool = False
    caption: str = ""
    keywords: list[str] = field(default_factory=list)
    faces: list[PicasaFaceEntry] = field(default_factory=list)
    album_tokens: list[str] = field(default_factory=list)


@dataclass
class PicasaAlbumEntry:
    token: str
    name: str
    description: str = ""


@dataclass
class PicasaImportPlan:
    root_dir: Path
    ini_files: int = 0
    entries: list[PicasaMediaEntry] = field(default_factory=list)
    albums: dict[str, PicasaAlbumEntry] = field(default_factory=dict)
    contacts_xml_path: Path | None = None
    unresolved_faces_count: int = 0
    folder_ini_mtimes: dict[str, int] = field(default_factory=dict)

    @property
    def stars_count(self) -> int:
        return sum(1 for e in self.entries if e.starred)

    @property
    def captions_count(self) -> int:
        return sum(1 for e in self.entries if e.caption)

    @property
    def tags_count(self) -> int:
        return sum(len(e.keywords) for e in self.entries)

    @property
    def faces_count(self) -> int:
        return sum(len(e.faces) for e in self.entries)


def decode_rect64(hex_str: str) -> tuple[float, float, float, float] | None:
    """Decodes Picasa 64-bit hex `rect64(L, T, R, B)` into normalized `(x, y, w, h)`."""
    try:
        val = int(hex_str.strip(), 16)
    except ValueError:
        return None
    left = ((val >> 48) & 0xFFFF) / 65535.0
    top = ((val >> 32) & 0xFFFF) / 65535.0
    right = ((val >> 16) & 0xFFFF) / 65535.0
    bottom = (val & 0xFFFF) / 65535.0
    w = max(0.0, min(1.0, right) - max(0.0, left))
    h = max(0.0, min(1.0, bottom) - max(0.0, top))
    if w <= 0.001 or h <= 0.001:
        return None
    return (max(0.0, left), max(0.0, top), w, h)


def find_picasa_contacts_xml(
    root_dir: Path | str | None = None,
    contacts_xml_path: Path | str | None = None,
) -> Path | None:
    """Locate Picasa `contacts.xml` checking explicit path, root folder, then AppData locations."""
    candidates: list[Path] = []
    if contacts_xml_path is not None and str(contacts_xml_path).strip():
        candidates.append(Path(contacts_xml_path))
    if root_dir is not None and str(root_dir).strip():
        rp = Path(root_dir)
        candidates.append(rp / "contacts.xml")
        candidates.append(rp / "Picasa" / "contacts.xml")
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidates.append(Path(local_app) / "Google" / "Picasa2" / "contacts" / "contacts.xml")
    app_data = os.environ.get("APPDATA", "")
    if app_data:
        candidates.append(Path(app_data) / "Google" / "Picasa2" / "contacts" / "contacts.xml")
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def parse_picasa_contacts_xml(contacts_xml_path: Path | str | None = None) -> dict[str, str]:
    """Loads `{contact_id_lower: display_name}` from Picasa `contacts.xml` if present."""
    p = find_picasa_contacts_xml(contacts_xml_path=contacts_xml_path)
    if p is None or is_cloud_only_file(p):
        return {}
    mapping: dict[str, str] = {}
    try:
        tree = ET.parse(p)
        for el in tree.getroot().iter("contact"):
            cid = str(el.attrib.get("id") or "").strip().lower()
            name = str(el.attrib.get("name") or el.attrib.get("display") or "").strip()
            if cid and name:
                mapping[cid] = name
    except Exception:
        return {}
    return mapping


def _parse_ini_sections(ini_path: Path) -> dict[str, dict[str, str]]:
    sections: dict[str, dict[str, str]] = {}
    cur_sec: str | None = None
    try:
        raw = ini_path.read_bytes()
    except OSError:
        return sections
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur_sec = line[1:-1].strip()
            sections.setdefault(cur_sec, {})
        elif "=" in line and cur_sec is not None:
            k, v = line.split("=", 1)
            sections[cur_sec][k.strip()] = v.strip()
    return sections


def scan_picasa_tree(
    root_dir: Path | str,
    contacts_xml_path: Path | str | None = None,
    *,
    include_subfolders: bool = True,
    preloaded_contacts: dict[str, str] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
) -> PicasaImportPlan:
    """Scans `root_dir` (and optionally subfolders) for `.picasa.ini` / `Picasa.ini` metadata without modifying the DB."""
    root = Path(root_dir)
    resolved_xml = find_picasa_contacts_xml(root_dir=root, contacts_xml_path=contacts_xml_path)
    plan = PicasaImportPlan(root_dir=root, contacts_xml_path=resolved_xml)
    if not root.is_dir():
        return plan

    if preloaded_contacts is not None:
        global_contacts = {str(k).strip().lower(): str(v) for k, v in preloaded_contacts.items() if k and v}
    else:
        global_contacts = parse_picasa_contacts_xml(resolved_xml) if resolved_xml is not None else {}
    ini_names = {".picasa.ini", "picasa.ini"}

    for dirpath, dirnames, filenames in os.walk(root):
        if cancel_check is not None and cancel_check():
            break
        if not include_subfolders:
            dirnames.clear()
        else:
            dirnames[:] = [d for d in dirnames if d.lower() not in _IGNORED_DIR_NAMES]
        for fn in filenames:
            if cancel_check is not None and cancel_check():
                break
            if fn.lower() not in ini_names:
                continue
            ini_path = Path(dirpath) / fn
            if is_cloud_only_file(ini_path):
                continue
            try:
                norm_dir = os.path.normcase(os.path.normpath(dirpath))
                plan.folder_ini_mtimes[norm_dir] = int(ini_path.stat().st_mtime)
            except OSError:
                pass
            plan.ini_files += 1
            if progress_cb is not None:
                progress_cb(plan.ini_files, dirpath)
            sections = _parse_ini_sections(ini_path)

            # Local [Contacts2] overrides/supplements global contacts.xml
            local_contacts = dict(global_contacts)
            for sec_name, kv in sections.items():
                if sec_name.lower() == "contacts2":
                    for cid, raw_val in kv.items():
                        person = raw_val.split(";", 1)[0].strip()
                        cid_low = cid.strip().lower()
                        if cid_low and person:
                            local_contacts[cid_low] = person

            for sec_name, kv in sections.items():
                low = sec_name.lower()
                if low in ("picasa", "contacts2", "encoding"):
                    continue
                if low.startswith(".album:"):
                    token = sec_name.split(":", 1)[1].strip()
                    aname = kv.get("name", "").strip()
                    if token and aname:
                        plan.albums[token] = PicasaAlbumEntry(
                            token=token,
                            name=aname,
                            description=kv.get("description", "").strip(),
                        )
                    continue

                # File section
                starred = kv.get("star", "").strip().lower() in ("yes", "1", "true")
                caption = kv.get("caption", "") or kv.get("description", "")
                raw_kw = kv.get("keywords", "")
                keywords = [k.strip() for k in raw_kw.split(",") if k.strip()] if raw_kw else []
                raw_alb = kv.get("albums", "")
                album_tokens = [a.strip() for a in raw_alb.split(",") if a.strip()] if raw_alb else []

                faces: list[PicasaFaceEntry] = []
                raw_faces = kv.get("faces", "")
                if raw_faces:
                    for rect_hex, cid in _RECT64_FACE_RE.findall(raw_faces):
                        cid_low = cid.strip().lower()
                        if not cid_low or cid_low == _IGNORED_FACE_CID:
                            continue
                        box = decode_rect64(rect_hex)
                        if box is None:
                            continue
                        pname = local_contacts.get(cid_low, "")
                        if not pname:
                            plan.unresolved_faces_count += 1
                            continue
                        faces.append(PicasaFaceEntry(pname, *box))

                if starred or caption or keywords or faces or album_tokens:
                    plan.entries.append(
                        PicasaMediaEntry(
                            folder_path=Path(dirpath),
                            filename=sec_name,
                            starred=starred,
                            caption=caption,
                            keywords=keywords,
                            faces=faces,
                            album_tokens=album_tokens,
                        )
                    )
    return plan


def count_plan_catalog_matches(
    repo: CatalogRepository,
    plan: PicasaImportPlan,
) -> tuple[int, int]:
    """Return `(matched_count, unmatched_count)` using one fast query per touched folder."""
    if not plan.entries:
        return (0, 0)
    conn = repo.engine.catalog_conn()
    folder_map = {
        os.path.normcase(os.path.normpath(str(f["path"]))): int(f["id"])
        for f in repo.get_folders()
    }
    by_folder: dict[int, list[str]] = {}
    unmatched = 0
    for entry in plan.entries:
        norm_dir = os.path.normcase(os.path.normpath(str(entry.folder_path)))
        fid = folder_map.get(norm_dir)
        if fid is None:
            unmatched += 1
            continue
        by_folder.setdefault(fid, []).append(entry.filename.lower())
    matched = 0
    for fid, fnames in by_folder.items():
        existing = {
            str(r[0]).lower()
            for r in conn.execute(
                "SELECT filename FROM media WHERE folder_id = ?;", (fid,)
            ).fetchall()
        }
        for fn_low in fnames:
            if fn_low in existing:
                matched += 1
            else:
                unmatched += 1
    return (matched, unmatched)


def apply_picasa_import(
    repo: CatalogRepository,
    plan: PicasaImportPlan,
    *,
    import_stars: bool = True,
    import_captions: bool = True,
    import_tags: bool = True,
    import_faces: bool = True,
    import_albums: bool = True,
    star_mode: Literal["favourites", "five_stars", "both"] = "favourites",
    overwrite_captions: bool = False,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, int]:
    """Applies a `PicasaImportPlan` to `CatalogRepository`, returning counts of updated items."""
    stats = {
        "matched": 0,
        "unmatched": 0,
        "stars": 0,
        "captions": 0,
        "tags": 0,
        "faces": 0,
        "albums": 0,
        "people_touched": 0,
    }
    if not plan.entries:
        return stats

    conn = repo.engine.catalog_conn()
    folder_map = {
        os.path.normcase(os.path.normpath(str(f["path"]))): int(f["id"])
        for f in repo.get_folders()
    }
    # Group entries by normalized folder so we preload each folder in 1 SQL query
    entries_by_fid: dict[int, list[PicasaMediaEntry]] = {}
    for entry in plan.entries:
        fid = folder_map.get(os.path.normcase(os.path.normpath(str(entry.folder_path))))
        if fid is None:
            stats["unmatched"] += 1
            continue
        entries_by_fid.setdefault(fid, []).append(entry)

    star_ids: list[int] = []
    caption_updates: dict[str, list[int]] = {}
    tag_media: dict[str, list[int]] = {}
    album_media: dict[str, list[int]] = {}
    touched_pids: set[int] = set()
    total_entries = len(plan.entries)
    done_entries = stats["unmatched"]

    for fid, folder_entries in entries_by_fid.items():
        if cancel_check is not None and cancel_check():
            break
        media_map: dict[str, tuple[int, str]] = {
            str(r[1]).lower(): (int(r[0]), str(r[2] or ""))
            for r in conn.execute(
                "SELECT id, filename, caption FROM media WHERE folder_id = ?;",
                (fid,),
            ).fetchall()
        }
        pending_faces: list[tuple[int, PicasaFaceEntry]] = []

        for entry in folder_entries:
            if cancel_check is not None and cancel_check():
                break
            done_entries += 1
            if progress_cb is not None:
                progress_cb(done_entries, total_entries)
            hit = media_map.get(entry.filename.lower())
            if hit is None:
                stats["unmatched"] += 1
                continue
            mid, existing_cap = hit
            stats["matched"] += 1

            if import_stars and entry.starred:
                star_ids.append(mid)

            if import_captions and entry.caption:
                if overwrite_captions or not existing_cap.strip():
                    caption_updates.setdefault(entry.caption, []).append(mid)

            if import_tags and entry.keywords:
                for kw in entry.keywords:
                    tag_media.setdefault(kw, []).append(mid)

            if import_faces and entry.faces:
                for face in entry.faces:
                    pending_faces.append((mid, face))

            if import_albums and entry.album_tokens:
                for tok in entry.album_tokens:
                    album_media.setdefault(tok, []).append(mid)

        # Batch all face inserts for this folder in a single transaction
        if import_faces and pending_faces:
            mids_for_faces = sorted({m for m, _ in pending_faces})
            with repo.engine.catalog_transaction() as tx:
                people_cache: dict[str, int] = {
                    str(r[1]).lower(): int(r[0])
                    for r in tx.execute("SELECT id, name FROM people;").fetchall()
                }
                existing_by_mid: dict[int, tuple[set[int], list[tuple[float, float, float, float]]]] = {}
                for i in range(0, len(mids_for_faces), 500):
                    chunk = mids_for_faces[i : i + 500]
                    ph = ",".join("?" for _ in chunk)
                    for r in tx.execute(
                        f"SELECT media_id, person_id, rect_x, rect_y, rect_w, rect_h "
                        f"FROM media_people WHERE state = 1 AND media_id IN ({ph});",
                        tuple(chunk),
                    ).fetchall():
                        m_id = int(r[0])
                        pids_set, boxes_list = existing_by_mid.setdefault(m_id, (set(), []))
                        if r[1] is not None:
                            pids_set.add(int(r[1]))
                        rw, rh = float(r[4] or 0.0), float(r[5] or 0.0)
                        if rw > 0.005 and rh > 0.005:
                            boxes_list.append((float(r[2] or 0.0), float(r[3] or 0.0), rw, rh))

                for mid, face in pending_faces:
                    name_low = face.person_name.lower()
                    pid = people_cache.get(name_low)
                    if pid is None:
                        cur = tx.execute("INSERT INTO people (name) VALUES (?);", (face.person_name,))
                        pid = int(cur.lastrowid)
                        people_cache[name_low] = pid

                    existing_pids, existing_boxes = existing_by_mid.setdefault(mid, (set(), []))
                    if pid in existing_pids:
                        continue
                    fw, fh = float(face.rect_w or 0.0), float(face.rect_h or 0.0)
                    if fw > 0.005 and fh > 0.005:
                        fx, fy = float(face.rect_x or 0.0), float(face.rect_y or 0.0)
                        overlaps_existing = False
                        for ex, ey, ew, eh in existing_boxes:
                            ix1, iy1 = max(fx, ex), max(fy, ey)
                            ix2, iy2 = min(fx + fw, ex + ew), min(fy + fh, ey + eh)
                            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
                            if inter > 0.0:
                                union = (fw * fh) + (ew * eh) - inter
                                if union > 0.0 and (inter / union) >= 0.45:
                                    overlaps_existing = True
                                    break
                        if overlaps_existing:
                            continue
                        existing_boxes.append((fx, fy, fw, fh))
                    existing_pids.add(pid)
                    touched_pids.add(pid)

                    tx.execute(
                        """
                        INSERT INTO media_people (media_id, person_id, state, rect_x, rect_y, rect_w, rect_h, is_manual)
                        VALUES (?, ?, 1, ?, ?, ?, ?, 1);
                        """,
                        (mid, pid, face.rect_x, face.rect_y, face.rect_w, face.rect_h),
                    )
                    stats["faces"] += 1

    if star_ids:
        if star_mode in ("favourites", "both"):
            repo.batch_update_favourite(star_ids, True)
        if star_mode in ("five_stars", "both"):
            repo.set_rating(star_ids, 5)
        stats["stars"] = len(star_ids)

    if caption_updates:
        for cap_text, mids in caption_updates.items():
            repo.set_caption(mids, cap_text)
            stats["captions"] += len(mids)

    if tag_media:
        for kw, mids in tag_media.items():
            found = repo.find_tag_by_leaf_name(kw) if hasattr(repo, "find_tag_by_leaf_name") else None
            tid = int(found["id"]) if found else repo.create_tag(kw)
            repo.assign_tag(mids, tid)
            stats["tags"] += len(mids)

    if touched_pids:
        with repo.engine.catalog_transaction() as tx:
            pids_list = list(touched_pids)
            ph = ",".join("?" for _ in pids_list)
            tx.execute(
                f"""
                UPDATE people
                SET confirmed_count = (
                    SELECT COUNT(*) FROM media_people mp
                    WHERE mp.person_id = people.id AND mp.state = 1
                )
                WHERE id IN ({ph});
                """,
                tuple(pids_list),
            )
        stats["people_touched"] = len(touched_pids)

    if import_albums and album_media:
        existing_albums = {a["name"].lower(): a for a in repo.get_albums_with_counts()}
        for tok, mids in album_media.items():
            alb_info = plan.albums.get(tok)
            aname = alb_info.name if alb_info else f"Picasa Album ({tok[:8]})"
            adesc = alb_info.description if alb_info else ""
            existing = existing_albums.get(aname.lower())
            first_valid_mid = int(mids[0]) if mids else None
            if existing is None:
                aid = repo.create_album(aname, description=adesc, cover_media_id=first_valid_mid)
                existing_albums[aname.lower()] = {"id": aid, "cover_media_id": first_valid_mid}
            else:
                aid = int(existing["id"])
            repo.add_media_to_album(aid, mids)
            if first_valid_mid is not None and existing is not None and existing.get("cover_media_id") is None:
                repo.set_album_cover(aid, first_valid_mid)
                existing["cover_media_id"] = first_valid_mid
            stats["albums"] += 1

    return stats
