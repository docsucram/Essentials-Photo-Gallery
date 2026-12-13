"""
4-Line Guided Upright Perspective Solver for Essentials Photo Gallery.
Accepts 1 to 4 user-drawn vertical/horizontal reference lines in image coordinates
and solves optimal `(straighten_deg, perspective_v, perspective_h)` parameters
matching `build_perspective_homography()`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

import numpy as np

from src.imaging.opencv_engine import build_perspective_homography

GuidePoint = tuple[float, float]
GuideLine = tuple[GuidePoint, GuidePoint]


def classify_guide_line(p1: GuidePoint, p2: GuidePoint) -> Literal["vertical", "horizontal"]:
    """Classify a reference line as vertical or horizontal from its dominant delta."""
    dx = abs(float(p2[0]) - float(p1[0]))
    dy = abs(float(p2[1]) - float(p1[1]))
    return "vertical" if dy >= dx else "horizontal"


def _transform_points(H: np.ndarray, pts: Sequence[GuidePoint]) -> np.ndarray:
    arr = np.asarray(
        [[float(x), float(y), 1.0] for (x, y) in pts],
        dtype=np.float64,
    )
    proj = arr @ H.T
    denom = np.where(np.abs(proj[:, 2:3]) < 1e-9, 1e-9, proj[:, 2:3])
    return proj[:, :2] / denom


def transform_lines_with_geometry(
    w: int,
    h: int,
    lines: Sequence[GuideLine],
    straighten_deg: float,
    perspective_v: float,
    perspective_h: float,
    *,
    inverse: bool = False,
) -> list[GuideLine]:
    """Forward-project or inverse-unproject guide lines through `build_perspective_homography`."""
    if not lines or w <= 0 or h <= 0:
        return [((float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))) for p1, p2 in lines]
    if (
        abs(straighten_deg) < 0.01
        and abs(perspective_v) < 0.1
        and abs(perspective_h) < 0.1
    ):
        return [((float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))) for p1, p2 in lines]
    H = build_perspective_homography(
        w,
        h,
        straighten_deg=float(straighten_deg),
        perspective_v=float(perspective_v),
        perspective_h=float(perspective_h),
    )
    if inverse:
        try:
            H = np.linalg.inv(H)
        except np.linalg.LinAlgError:
            return [((float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1]))) for p1, p2 in lines]

    flat_pts: list[GuidePoint] = []
    for p1, p2 in lines:
        flat_pts.append(p1)
        flat_pts.append(p2)
    mapped = _transform_points(H, flat_pts)
    out: list[GuideLine] = []
    for i in range(0, len(mapped), 2):
        q1 = (float(mapped[i, 0]), float(mapped[i, 1]))
        q2 = (float(mapped[i + 1, 0]), float(mapped[i + 1, 1]))
        out.append((q1, q2))
    return out


def solve_guided_upright(
    w: int,
    h: int,
    lines: Sequence[GuideLine],
) -> tuple[float, float, float]:
    """
    Solve `(straighten_deg, perspective_v, perspective_h)` so the supplied guide lines
    become upright (x1 == x2 for vertical lines, y1 == y2 for horizontal lines).
    """
    if w <= 0 or h <= 0 or not lines:
        return (0.0, 0.0, 0.0)

    valid_lines: list[tuple[GuideLine, Literal["vertical", "horizontal"]]] = []
    v_count = 0
    h_count = 0
    for p1, p2 in lines[:4]:
        dx = float(p2[0]) - float(p1[0])
        dy = float(p2[1]) - float(p1[1])
        if math.hypot(dx, dy) < 8.0:
            continue
        kind = classify_guide_line(p1, p2)
        if kind == "vertical":
            # Orient top-to-bottom so dy > 0 for consistent residual sign
            norm_line = (p1, p2) if dy >= 0.0 else (p2, p1)
            v_count += 1
        else:
            # Orient left-to-right so dx > 0 for consistent residual sign
            norm_line = (p1, p2) if dx >= 0.0 else (p2, p1)
            h_count += 1
        valid_lines.append((norm_line, kind))

    if not valid_lines:
        return (0.0, 0.0, 0.0)

    if len(valid_lines) == 1:
        active = [0]
    elif v_count >= 2 and h_count == 0:
        active = [0, 1]
    elif h_count >= 2 and v_count == 0:
        active = [0, 2]
    else:
        active = [0, 1, 2]

    # Normalized optimization coordinates u in [-1, 1]: (deg/15, pv/100, ph/100)
    scales = np.array([15.0, 100.0, 100.0], dtype=np.float64)
    flat_pts: list[GuidePoint] = []
    kinds: list[Literal["vertical", "horizontal"]] = []
    for (p1, p2), k in valid_lines:
        flat_pts.append(p1)
        flat_pts.append(p2)
        kinds.append(k)

    def _residuals(u_vec: np.ndarray) -> np.ndarray:
        deg = float(np.clip(u_vec[0] * 15.0, -15.0, 15.0))
        pv = float(np.clip(u_vec[1] * 100.0, -100.0, 100.0))
        ph = float(np.clip(u_vec[2] * 100.0, -100.0, 100.0))
        H = build_perspective_homography(
            w, h, straighten_deg=deg, perspective_v=pv, perspective_h=ph
        )
        mapped = _transform_points(H, flat_pts)
        res = np.empty(len(kinds), dtype=np.float64)
        for i, kind in enumerate(kinds):
            q1 = mapped[2 * i]
            q2 = mapped[2 * i + 1]
            dx_q = float(q2[0] - q1[0])
            dy_q = float(q2[1] - q1[1])
            seg_len = max(1e-6, math.hypot(dx_q, dy_q))
            res[i] = (dx_q / seg_len) if kind == "vertical" else (dy_q / seg_len)
        return res

    u = np.zeros(3, dtype=np.float64)
    eps = 2e-3
    lam = 1e-3
    k_active = len(active)

    for _ in range(25):
        r = _residuals(u)
        err2 = float(np.dot(r, r))
        if err2 < 1e-10:
            break
        J = np.zeros((len(kinds), k_active), dtype=np.float64)
        for col, idx in enumerate(active):
            u_p = u.copy()
            u_p[idx] = min(1.0, u[idx] + eps)
            u_m = u.copy()
            u_m[idx] = max(-1.0, u[idx] - eps)
            denom = u_p[idx] - u_m[idx]
            if denom > 1e-9:
                J[:, col] = (_residuals(u_p) - _residuals(u_m)) / denom

        JTJ = J.T @ J + lam * np.eye(k_active, dtype=np.float64)
        g = J.T @ r
        try:
            step_sub = -np.linalg.solve(JTJ, g)
        except np.linalg.LinAlgError:
            break

        if float(np.linalg.norm(step_sub)) < 1e-5:
            break

        accepted = False
        alpha = 1.0
        for _ls in range(6):
            cand = u.copy()
            for col, idx in enumerate(active):
                cand[idx] = float(np.clip(u[idx] + alpha * step_sub[col], -1.0, 1.0))
            r_cand = _residuals(cand)
            if float(np.dot(r_cand, r_cand)) < err2:
                u = cand
                accepted = True
                break
            alpha *= 0.5
        if not accepted:
            lam *= 10.0
            if lam > 10.0:
                break
        else:
            lam = max(1e-4, lam * 0.5)

    out_deg = round(float(np.clip(u[0] * scales[0], -15.0, 15.0)), 1)
    out_pv = round(float(np.clip(u[1] * scales[1], -100.0, 100.0)), 1) if 1 in active else 0.0
    out_ph = round(float(np.clip(u[2] * scales[2], -100.0, 100.0)), 1) if 2 in active else 0.0
    if abs(out_deg) < 0.05:
        out_deg = 0.0
    if abs(out_pv) < 0.05:
        out_pv = 0.0
    if abs(out_ph) < 0.05:
        out_ph = 0.0
    return (out_deg, out_pv, out_ph)
