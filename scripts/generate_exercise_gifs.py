#!/usr/bin/env python3
"""Generate sleek, biomechanically accurate dark-studio animated GIFs for all 28 FitSense exercises."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT_DIR / "data" / "exercises.json"
ASSETS_EX_DIR = ROOT_DIR / "assets" / "exercises"

W2, H2 = 880, 520  # 2x supersampled canvas
OUT_W, OUT_H = 440, 260
FLOOR_Y = 448
N_FRAMES = 24
FRAME_DURATION_MS = 90

# FitSense dark-studio palette
BG_TOP = np.array([11, 18, 33], dtype=np.float32)       # #0B1221
BG_HORIZON = np.array([17, 30, 56], dtype=np.float32)   # #111E38
BG_FLOOR = np.array([9, 15, 29], dtype=np.float32)      # #090F1D

FAR_FILL = (59, 76, 107)      # #3B4C6B
FAR_OUTLINE = (78, 99, 136)
TORSO_FILL = (30, 44, 70)     # #1E2C46
TORSO_OUTLINE = (96, 122, 162)
NEAR_FILL = (206, 217, 232)   # #CED9E8
NEAR_OUTLINE = (238, 244, 252)
JOINT_DOT = (148, 163, 184)
SKIN_TONE = (224, 233, 245)
SHORTS_FILL = (38, 56, 89)
SHOE_FILL = (45, 212, 191)    # teal accent shoes
CYAN = (56, 189, 248)         # #38BDF8
EMERALD = (52, 211, 153)      # #34D399
AMBER = (245, 158, 11)        # #F59E0B
PROP_DARK = (36, 52, 79)
PROP_EDGE = (82, 106, 144)

MUSCLE_VI = {
    "chest": "Ngực",
    "back": "Lưng & Xô",
    "shoulders": "Vai",
    "triceps": "Tay sau",
    "biceps": "Tay trước",
    "core": "Bụng & Core",
    "quads": "Đùi trước",
    "glutes": "Mông",
    "hamstrings": "Đùi sau",
    "calves": "Bắp chân",
    "hip_flexors": "Gập hông",
}


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


FONT_BOLD = _load_font(22, bold=True)
FONT_SMALL = _load_font(19, bold=True)


def _build_studio_bg() -> Image.Image:
    """Precompute a clean vector-like dark-studio backdrop for crisp delta GIF compression."""
    img = Image.new("RGB", (W2, H2), (11, 18, 33))  # #0B1221
    draw = ImageDraw.Draw(img)
    # Clean floor plane
    draw.rectangle([0, FLOOR_Y, W2, H2], fill=(8, 14, 26))
    # Crisp studio stage halo (flat vector bands -> zero gradient banding & tiny GIF size)
    draw.ellipse([110, 62, W2 - 110, FLOOR_Y + 34], fill=(15, 25, 46))
    draw.ellipse([215, 112, W2 - 215, FLOOR_Y + 12], fill=(19, 32, 58))
    # Crisp horizon line + floor spotlight pad
    draw.line([(48, FLOOR_Y), (W2 - 48, FLOOR_Y)], fill=(45, 72, 112), width=3)
    draw.ellipse([270, FLOOR_Y - 6, W2 - 270, FLOOR_Y + 18], fill=(12, 22, 40))
    return img


STUDIO_BG = _build_studio_bg()


def _build_shared_palette(sample_frames: list[Image.Image]) -> Image.Image:
    """Create a deterministic 64-color palette shared across all frames for crisp delta compression."""
    strip = Image.new("RGB", (OUT_W * len(sample_frames), OUT_H))
    for idx, frame in enumerate(sample_frames):
        strip.paste(frame, (idx * OUT_W, 0))
    return strip.quantize(colors=64, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)


def ease_cycle(i: int, n: int = N_FRAMES) -> float:
    """Smooth cosine phase curve 0 -> 1 -> 0 over `n` frames."""
    return 0.5 - 0.5 * math.cos(2.0 * math.pi * i / n)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_pt(p1: tuple[float, float], p2: tuple[float, float], t: float) -> tuple[float, float]:
    return (lerp(p1[0], p2[0], t), lerp(p1[1], p2[1], t))


def fk(origin: tuple[float, float], length: float, angle_deg: float) -> tuple[float, float]:
    """Forward kinematics in screen coords (0 deg = +x right, +90 deg = +y down)."""
    rad = math.radians(angle_deg)
    return (origin[0] + length * math.cos(rad), origin[1] + length * math.sin(rad))


def solve_2bone_ik(
    root: tuple[float, float],
    target: tuple[float, float],
    l1: float,
    l2: float,
    bend_sign: int = -1,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Analytic 2-bone IK preserving exact bone lengths."""
    rx, ry = root
    tx, ty = target
    dx, dy = tx - rx, ty - ry
    dist = math.hypot(dx, dy)
    min_d = abs(l1 - l2) + 0.5
    max_d = l1 + l2 - 0.5
    if dist < 1e-4:
        dx, dy, dist = 1.0, 0.0, min_d
    elif dist < min_d:
        scale = min_d / dist
        dx, dy, dist = dx * scale, dy * scale, min_d
    elif dist > max_d:
        scale = max_d / dist
        dx, dy, dist = dx * scale, dy * scale, max_d

    cos_a = max(-1.0, min(1.0, (l1 * l1 + dist * dist - l2 * l2) / (2.0 * l1 * dist)))
    ang_offset = math.acos(cos_a)
    base_ang = math.atan2(dy, dx)
    joint_ang = base_ang + bend_sign * ang_offset
    mid = (rx + l1 * math.cos(joint_ang), ry + l1 * math.sin(joint_ang))
    end = (rx + dx, ry + dy)
    return mid, end


def draw_capsule(
    draw: ImageDraw.ImageDraw,
    p1: tuple[float, float],
    p2: tuple[float, float],
    r1: float,
    r2: float,
    fill: tuple[int, int, int],
    outline: tuple[int, int, int] | None = None,
    glow: tuple[int, int, int] | None = None,
) -> None:
    """Draw a smooth tapered capsule segment between p1 and p2."""
    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy)
    if d < 1e-3:
        r = max(r1, r2)
        draw.ellipse([x1 - r, y1 - r, x1 + r, y1 + r], fill=fill, outline=outline, width=2)
        return
    nx, ny = -dy / d, dx / d

    if glow is not None:
        gr1, gr2 = r1 + 5.5, r2 + 5.5
        gpoly = [
            (x1 + nx * gr1, y1 + ny * gr1),
            (x2 + nx * gr2, y2 + ny * gr2),
            (x2 - nx * gr2, y2 - ny * gr2),
            (x1 - nx * gr1, y1 - ny * gr1),
        ]
        draw.ellipse([x1 - gr1, y1 - gr1, x1 + gr1, y1 + gr1], fill=glow)
        draw.ellipse([x2 - gr2, y2 - gr2, x2 + gr2, y2 + gr2], fill=glow)
        draw.polygon(gpoly, fill=glow)

    poly = [
        (x1 + nx * r1, y1 + ny * r1),
        (x2 + nx * r2, y2 + ny * r2),
        (x2 - nx * r2, y2 - ny * r2),
        (x1 - nx * r1, y1 - ny * r1),
    ]
    if outline is not None:
        or1, or2 = r1 + 2.2, r2 + 2.2
        opoly = [
            (x1 + nx * or1, y1 + ny * or1),
            (x2 + nx * or2, y2 + ny * or2),
            (x2 - nx * or2, y2 - ny * or2),
            (x1 - nx * or1, y1 - ny * or1),
        ]
        draw.ellipse([x1 - or1, y1 - or1, x1 + or1, y1 + or1], fill=outline)
        draw.ellipse([x2 - or2, y2 - or2, x2 + or2, y2 + or2], fill=outline)
        draw.polygon(opoly, fill=outline)

    draw.ellipse([x1 - r1, y1 - r1, x1 + r1, y1 + r1], fill=fill)
    draw.ellipse([x2 - r2, y2 - r2, x2 + r2, y2 + r2], fill=fill)
    draw.polygon(poly, fill=fill)


def draw_head(
    draw: ImageDraw.ImageDraw,
    center: tuple[float, float],
    radius: float = 23.0,
    fill: tuple[int, int, int] = NEAR_FILL,
    outline: tuple[int, int, int] = NEAR_OUTLINE,
) -> None:
    cx, cy = center
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        fill=fill,
        outline=outline,
        width=3,
    )
    # Subtle studio rim highlight
    draw.arc(
        [cx - radius + 4, cy - radius + 4, cx + radius - 4, cy + radius - 4],
        start=205,
        end=310,
        fill=(255, 255, 255),
        width=2,
    )


def draw_shoe(
    draw: ImageDraw.ImageDraw,
    ankle: tuple[float, float],
    toe: tuple[float, float],
    fill: tuple[int, int, int] = SHOE_FILL,
) -> None:
    draw_capsule(draw, ankle, toe, 8.5, 6.5, fill=fill, outline=(204, 251, 241))


def draw_shadow(draw: ImageDraw.ImageDraw, cx: float, rx: float, cy: float = FLOOR_Y + 4) -> None:
    draw.ellipse([cx - rx, cy - 8, cx + rx, cy + 8], fill=(5, 9, 18))


def draw_mat(draw: ImageDraw.ImageDraw, x1: float, x2: float, y: float = FLOOR_Y - 3) -> None:
    draw.rounded_rectangle([x1, y - 5, x2, y + 6], radius=6, fill=(24, 54, 72), outline=(45, 212, 191), width=2)


def draw_bench(draw: ImageDraw.ImageDraw, x1: float, x2: float, top_y: float, floor_y: float = FLOOR_Y) -> None:
    # Support legs
    draw.rounded_rectangle([x1 + 14, top_y + 10, x1 + 28, floor_y], radius=4, fill=PROP_DARK, outline=PROP_EDGE, width=2)
    draw.rounded_rectangle([x2 - 28, top_y + 10, x2 - 14, floor_y], radius=4, fill=PROP_DARK, outline=PROP_EDGE, width=2)
    # Top cushion
    draw.rounded_rectangle([x1, top_y, x2, top_y + 20], radius=8, fill=(45, 66, 98), outline=(100, 134, 182), width=2)


def draw_wall(draw: ImageDraw.ImageDraw, x: float = 695, y1: float = 82, y2: float = FLOOR_Y) -> None:
    draw.rounded_rectangle([x, y1, x + 28, y2], radius=6, fill=(28, 42, 68), outline=(92, 122, 168), width=3)


def draw_band(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]]) -> None:
    if len(pts) < 2:
        return
    draw.line(pts, fill=(146, 86, 12), width=11, joint="curve")
    draw.line(pts, fill=AMBER, width=6, joint="curve")


def draw_muscle_pulse(draw: ImageDraw.ImageDraw, center: tuple[float, float], t: float, r: float = 28) -> None:
    cx, cy = center
    pulse = r + 10.0 * math.sin(math.pi * t)
    draw.ellipse([cx - pulse, cy - pulse * 0.65, cx + pulse, cy + pulse * 0.65], outline=EMERALD, width=3)


def draw_side_figure(
    draw: ImageDraw.ImageDraw,
    *,
    hip: tuple[float, float],
    shoulder: tuple[float, float],
    head: tuple[float, float],
    far_knee: tuple[float, float],
    far_ankle: tuple[float, float],
    far_toe: tuple[float, float] | None,
    near_knee: tuple[float, float],
    near_ankle: tuple[float, float],
    near_toe: tuple[float, float] | None,
    far_elbow: tuple[float, float],
    far_wrist: tuple[float, float],
    near_elbow: tuple[float, float],
    near_wrist: tuple[float, float],
    highlights: set[str],
    draw_behind_props=None,
    draw_mid_props=None,
    draw_front_props=None,
) -> None:
    """Render an anatomically layered side/three-quarter figure with target-muscle cyan glow."""
    if draw_behind_props:
        draw_behind_props(draw)

    glow_leg = (24, 118, 175) if highlights & {"quads", "glutes", "hamstrings"} else None
    glow_calf = (24, 118, 175) if "calves" in highlights else None
    glow_arm = (24, 118, 175) if highlights & {"triceps", "biceps", "shoulders"} else None
    glow_torso = (24, 118, 175) if highlights & {"chest", "back", "core", "shoulders", "glutes"} else None

    near_thigh_col = CYAN if highlights & {"quads", "hamstrings"} else NEAR_FILL
    near_shin_col = CYAN if "calves" in highlights else NEAR_FILL
    near_upper_arm_col = CYAN if highlights & {"triceps", "biceps", "shoulders"} else NEAR_FILL
    near_forearm_col = CYAN if "biceps" in highlights else NEAR_FILL
    torso_col = (24, 96, 138) if glow_torso else TORSO_FILL
    torso_edge = CYAN if glow_torso else TORSO_OUTLINE

    # 1. Far limbs (behind torso)
    draw_capsule(draw, far_knee, far_ankle, 12, 8.5, fill=FAR_FILL, outline=FAR_OUTLINE)
    draw_capsule(draw, hip, far_knee, 16, 12, fill=FAR_FILL, outline=FAR_OUTLINE)
    if far_toe is not None:
        draw_shoe(draw, far_ankle, far_toe, fill=(32, 138, 132))
    draw_capsule(draw, far_elbow, far_wrist, 9.5, 7, fill=FAR_FILL, outline=FAR_OUTLINE)
    draw_capsule(draw, shoulder, far_elbow, 11, 9.5, fill=FAR_FILL, outline=FAR_OUTLINE)

    if draw_mid_props:
        draw_mid_props(draw)

    # 2. Neck + Head (drawn before torso collar so shirt overlaps cleanly)
    draw_capsule(draw, shoulder, head, 8.5, 7.5, fill=SKIN_TONE, outline=NEAR_OUTLINE)
    draw_head(draw, head, radius=22.0, fill=SKIN_TONE, outline=NEAR_OUTLINE)

    # 3. Torso + Pelvis
    draw_capsule(draw, hip, shoulder, 18, 22, fill=torso_col, outline=torso_edge, glow=glow_torso)
    # Highlight core or chest or glute accent badge right on silhouette
    if "core" in highlights or "hip_flexors" in highlights:
        draw_capsule(draw, lerp_pt(hip, shoulder, 0.16), lerp_pt(hip, shoulder, 0.56), 14, 15, fill=CYAN)
    if "chest" in highlights:
        chest_p1 = lerp_pt(hip, shoulder, 0.66)
        chest_p2 = lerp_pt(hip, shoulder, 0.90)
        draw_capsule(draw, chest_p1, chest_p2, 15, 17, fill=CYAN)
    if "glutes" in highlights:
        draw.ellipse([hip[0] - 18, hip[1] - 16, hip[0] + 18, hip[1] + 16], fill=CYAN, outline=NEAR_OUTLINE, width=2)
    else:
        draw.ellipse([hip[0] - 17, hip[1] - 15, hip[0] + 17, hip[1] + 15], fill=SHORTS_FILL, outline=torso_edge, width=2)

    # 3. Near leg
    draw_capsule(draw, near_knee, near_ankle, 13, 9, fill=near_shin_col, outline=NEAR_OUTLINE, glow=glow_calf)
    draw_capsule(draw, hip, near_knee, 17.5, 13, fill=near_thigh_col, outline=NEAR_OUTLINE, glow=glow_leg)
    if near_toe is not None:
        draw_shoe(draw, near_ankle, near_toe, fill=SHOE_FILL)

    # 4. Near arm
    draw_capsule(draw, shoulder, near_elbow, 12, 10, fill=near_upper_arm_col, outline=NEAR_OUTLINE, glow=glow_arm)
    draw_capsule(draw, near_elbow, near_wrist, 10, 7.5, fill=near_forearm_col, outline=NEAR_OUTLINE)
    draw.ellipse([near_wrist[0] - 8, near_wrist[1] - 8, near_wrist[0] + 8, near_wrist[1] + 8], fill=SKIN_TONE, outline=NEAR_OUTLINE, width=2)

    if draw_front_props:
        draw_front_props(draw)


def draw_front_figure(
    draw: ImageDraw.ImageDraw,
    *,
    pelvis: tuple[float, float],
    chest_center: tuple[float, float],
    head: tuple[float, float],
    left_hip: tuple[float, float],
    right_hip: tuple[float, float],
    left_knee: tuple[float, float],
    right_knee: tuple[float, float],
    left_ankle: tuple[float, float],
    right_ankle: tuple[float, float],
    left_shoulder: tuple[float, float],
    right_shoulder: tuple[float, float],
    left_elbow: tuple[float, float],
    right_elbow: tuple[float, float],
    left_wrist: tuple[float, float],
    right_wrist: tuple[float, float],
    highlights: set[str],
    draw_mid_props=None,
    draw_front_props=None,
) -> None:
    """Render an athletic front-facing figure."""
    torso_glow = (24, 118, 175) if highlights & {"core", "back", "shoulders", "chest"} else None
    leg_col = CYAN if highlights & {"quads", "glutes"} else NEAR_FILL
    calf_col = CYAN if "calves" in highlights else NEAR_FILL
    arm_col = CYAN if highlights & {"shoulders", "back", "triceps", "biceps"} else NEAR_FILL

    # Legs
    for h_pt, k_pt, a_pt, foot_dir in (
        (left_hip, left_knee, left_ankle, -1),
        (right_hip, right_knee, right_ankle, 1),
    ):
        draw_capsule(draw, k_pt, a_pt, 12.5, 8.5, fill=calf_col, outline=NEAR_OUTLINE)
        draw_capsule(draw, h_pt, k_pt, 16.5, 12.5, fill=leg_col, outline=NEAR_OUTLINE)
        draw_shoe(draw, a_pt, (a_pt[0] + foot_dir * 16, a_pt[1] + 4), fill=SHOE_FILL)

    if draw_mid_props:
        draw_mid_props(draw)

    # Neck + Head (drawn before torso so collar cleanly overlaps base of neck)
    neck_base = (chest_center[0], chest_center[1] - 10)
    draw_capsule(draw, neck_base, head, 8.5, 8.0, fill=SKIN_TONE, outline=NEAR_OUTLINE)
    draw_head(draw, head, radius=22, fill=SKIN_TONE, outline=NEAR_OUTLINE)

    # Sculpted V-taper torso polygon
    poly = [
        (left_shoulder[0] - 4, left_shoulder[1] - 4),
        (right_shoulder[0] + 4, right_shoulder[1] - 4),
        (right_hip[0] + 6, right_hip[1]),
        (left_hip[0] - 6, left_hip[1]),
    ]
    if torso_glow:
        draw.polygon(poly, fill=(24, 96, 138), outline=CYAN, width=4)
    else:
        draw.polygon(poly, fill=TORSO_FILL, outline=TORSO_OUTLINE, width=3)

    if "core" in highlights:
        draw.rounded_rectangle(
            [pelvis[0] - 16, chest_center[1] + 10, pelvis[0] + 16, pelvis[1] - 4],
            radius=8,
            fill=CYAN,
        )
    if "shoulders" in highlights or "back" in highlights:
        draw_capsule(draw, left_shoulder, right_shoulder, 11, 11, fill=CYAN, outline=NEAR_OUTLINE)

    # Shorts
    draw_capsule(draw, left_hip, right_hip, 13, 13, fill=SHORTS_FILL, outline=TORSO_OUTLINE)

    # Arms
    for s_pt, e_pt, w_pt in (
        (left_shoulder, left_elbow, left_wrist),
        (right_shoulder, right_elbow, right_wrist),
    ):
        draw_capsule(draw, s_pt, e_pt, 11.5, 9.5, fill=arm_col, outline=NEAR_OUTLINE, glow=torso_glow)
        draw_capsule(draw, e_pt, w_pt, 9.5, 7, fill=arm_col if "shoulders" in highlights else NEAR_FILL, outline=NEAR_OUTLINE)
        draw.ellipse([w_pt[0] - 7.5, w_pt[1] - 7.5, w_pt[0] + 7.5, w_pt[1] + 7.5], fill=SKIN_TONE, outline=NEAR_OUTLINE, width=2)

    if draw_front_props:
        draw_front_props(draw)


# ==============================================================================
# 28 Exercise Frame Pose Builders
# ==============================================================================

def _pose_squat(draw: ImageDraw.ImageDraw, i: int, hl: set[str], *, chair: bool = False) -> tuple[str, float]:
    p = ease_cycle(i)
    hip = (lerp(435, 365, p), lerp(282, 362, p))
    shoulder = (hip[0] + lerp(10, 42, p), hip[1] - lerp(112, 92, p))
    head = (shoulder[0] + lerp(6, 16, p), shoulder[1] - 34)
    near_ankle = (446, FLOOR_Y - 12)
    far_ankle = (426, FLOOR_Y - 14)
    near_knee, _ = solve_2bone_ik(hip, near_ankle, 88, 86, bend_sign=-1)
    far_knee, _ = solve_2bone_ik((hip[0] - 8, hip[1] - 2), far_ankle, 88, 86, bend_sign=-1)
    # Arms swing forward for counterbalance as hips drop
    arm_ang = lerp(74, 6, p)
    near_elbow = fk(shoulder, 52, arm_ang + 10)
    near_wrist = fk(near_elbow, 48, arm_ang - 8)
    far_elbow = fk((shoulder[0] + 4, shoulder[1] - 2), 50, arm_ang + 6)
    far_wrist = fk(far_elbow, 46, arm_ang - 10)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, lerp(435, 420, p), lerp(70, 88, p))
        if chair:
            # Chair behind athlete (x: 245..350)
            draw_bench(d, 255, 355, 362, FLOOR_Y)
            d.rounded_rectangle([255, 252, 273, 370], radius=6, fill=(45, 66, 98), outline=(100, 134, 182), width=2)

    draw_side_figure(
        draw,
        hip=hip,
        shoulder=shoulder,
        head=head,
        far_knee=far_knee,
        far_ankle=far_ankle,
        far_toe=(far_ankle[0] + 24, FLOOR_Y - 6),
        near_knee=near_knee,
        near_ankle=near_ankle,
        near_toe=(near_ankle[0] + 26, FLOOR_Y - 4),
        far_elbow=far_elbow,
        far_wrist=far_wrist,
        near_elbow=near_elbow,
        near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=behind,
    )
    if chair:
        return ("Chạm nhẹ ghế" if p > 0.65 else ("Ngồi xuống" if i < N_FRAMES // 2 else "Đứng thẳng")), p
    return ("Giữ đáy Squat" if p > 0.72 else ("Hạ hông xuống" if i < N_FRAMES // 2 else "Đẩy gót đứng lên")), p


def _pose_push_up_family(
    draw: ImageDraw.ImageDraw, i: int, hl: set[str], *, variant: str = "standard"
) -> tuple[str, float]:
    p = ease_cycle(i)
    if variant == "wall":
        ankle = (465.0, FLOOR_Y - 12.0)
        body_ang = lerp(-75.5, -60.5, p)
        near_knee = fk(ankle, 86.0, body_ang)
        hip = fk(near_knee, 86.0, body_ang)
        shoulder = fk(hip, 118.0, body_ang)
        head = fk(shoulder, 36.0, body_ang - 6.0)
        wrist = (648.0, 194.0)
        far_wrist = (648.0, 186.0)
        far_knee = (near_knee[0] - 6.0, near_knee[1] - 3.0)
        near_elbow, wrist = solve_2bone_ik(shoulder, wrist, 64, 62, bend_sign=1)
        far_elbow, far_wrist = solve_2bone_ik((shoulder[0] + 4.0, shoulder[1] - 6.0), far_wrist, 64, 62, bend_sign=1)

        def behind(d: ImageDraw.ImageDraw) -> None:
            draw_shadow(d, 515, 115)
            draw_wall(d, x=655, y1=90, y2=FLOOR_Y)

        draw_side_figure(
            draw,
            hip=hip, shoulder=shoulder, head=head,
            far_knee=far_knee, far_ankle=(ankle[0] - 12.0, ankle[1] - 2.0), far_toe=(ankle[0] + 8.0, FLOOR_Y - 6.0),
            near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] + 22.0, FLOOR_Y - 4.0),
            far_elbow=far_elbow, far_wrist=far_wrist,
            near_elbow=near_elbow, near_wrist=wrist,
            highlights=hl, draw_behind_props=behind,
        )
        return ("Ép ngực gần tường" if p > 0.65 else ("Co tay hạ ngực" if i < N_FRAMES // 2 else "Đẩy thẳng tay")), p

    if variant == "incline":
        ankle = (228, FLOOR_Y - 12)
        wrist = (594, 342)
        far_wrist = (604, 338)
        bench_top = 344
        sh_top = (544, 240)
        sh_bot = (566, 294)
        shoulder = lerp_pt(sh_top, sh_bot, p)
        body_ang = math.atan2(shoulder[1] - ankle[1], shoulder[0] - ankle[0])
        hip = (ankle[0] + 160 * math.cos(body_ang), ankle[1] + 160 * math.sin(body_ang))
        head = (shoulder[0] + 32 * math.cos(body_ang), shoulder[1] + 32 * math.sin(body_ang) - 10)
        near_knee = lerp_pt(ankle, hip, 0.50)
        far_knee = (near_knee[0] - 4, near_knee[1] - 4)
        near_elbow, _ = solve_2bone_ik(shoulder, wrist, 62, 60, bend_sign=1)
        far_elbow, _ = solve_2bone_ik((shoulder[0] + 5, shoulder[1] - 4), far_wrist, 62, 60, bend_sign=1)

        def behind(d: ImageDraw.ImageDraw) -> None:
            draw_shadow(d, 415, 170)
            draw_bench(d, 556, 670, bench_top, FLOOR_Y)

        draw_side_figure(
            draw,
            hip=hip, shoulder=shoulder, head=head,
            far_knee=far_knee, far_ankle=(ankle[0] - 10, ankle[1] - 2), far_toe=(ankle[0] + 6, FLOOR_Y - 4),
            near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] + 14, FLOOR_Y - 4),
            far_elbow=far_elbow, far_wrist=far_wrist,
            near_elbow=near_elbow, near_wrist=wrist,
            highlights=hl, draw_behind_props=behind,
        )
        return ("Hạ ngực xuống" if i < N_FRAMES // 2 else "Đẩy thân lên"), p

    if variant == "knee":
        knee = (336.0, FLOOR_Y - 18.0)
        ankle = fk(knee, 84.0, -158.0)
        wrist = (534.0, FLOOR_Y - 14.0)
        far_wrist = (542.0, FLOOR_Y - 18.0)
        body_ang = lerp(-31.0, -12.0, p)
        hip = fk(knee, 90.0, body_ang)
        shoulder = fk(hip, 120.0, body_ang)
        head = fk(shoulder, 36.0, body_ang - 5.0)
        near_elbow, wrist = solve_2bone_ik(shoulder, wrist, 62, 60, bend_sign=1)
        far_elbow, far_wrist = solve_2bone_ik((shoulder[0] + 4.0, shoulder[1] - 5.0), far_wrist, 62, 60, bend_sign=1)

        def behind(d: ImageDraw.ImageDraw) -> None:
            draw_shadow(d, 415, 185)
            draw_mat(d, 210, 610)

        draw_side_figure(
            draw,
            hip=hip, shoulder=shoulder, head=head,
            far_knee=(knee[0] - 8.0, knee[1] - 4.0), far_ankle=(ankle[0] - 6.0, ankle[1] - 4.0), far_toe=None,
            near_knee=knee, near_ankle=ankle, near_toe=(ankle[0] - 10.0, ankle[1] + 12.0),
            far_elbow=far_elbow, far_wrist=far_wrist,
            near_elbow=near_elbow, near_wrist=wrist,
            highlights=hl, draw_behind_props=behind,
        )
        return ("Hạ thân có kiểm soát" if i < N_FRAMES // 2 else "Đẩy mạnh tay lên"), p

    # Standard push-up
    ankle = (235, FLOOR_Y - 14)
    wrist = (602, FLOOR_Y - 10)
    far_wrist = (612, FLOOR_Y - 14)
    sh_top = (576, 326)
    sh_bot = (588, 392)
    shoulder = lerp_pt(sh_top, sh_bot, p)
    body_ang = math.atan2(shoulder[1] - ankle[1], shoulder[0] - ankle[0])
    hip = (ankle[0] + 185 * math.cos(body_ang), ankle[1] + 185 * math.sin(body_ang))
    head = (shoulder[0] + 36 * math.cos(body_ang), shoulder[1] + 36 * math.sin(body_ang) - 4)
    near_knee = lerp_pt(ankle, hip, 0.50)
    far_knee = (near_knee[0] - 4, near_knee[1] - 3)
    near_elbow, _ = solve_2bone_ik(shoulder, wrist, 62, 60, bend_sign=1)
    far_elbow, _ = solve_2bone_ik((shoulder[0] + 4, shoulder[1] - 4), far_wrist, 62, 60, bend_sign=1)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=(ankle[0] - 8, ankle[1] - 3), far_toe=None,
        near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] - 12, FLOOR_Y - 4),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=wrist,
        highlights=hl,
        draw_behind_props=lambda d: draw_shadow(d, 430, 210),
    )
    return ("Hạ ngực sát sàn" if p > 0.65 else ("Gập khuỷu hạ xuống" if i < N_FRAMES // 2 else "Đẩy người thẳng thân")), p


def _pose_plank(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    p = ease_cycle(i)
    breath = math.sin(2.0 * math.pi * i / N_FRAMES) * 3.0
    ankle = (232, FLOOR_Y - 18)
    hip = (412, 348 + breath)
    shoulder = (566, 342 + breath * 0.6)
    head = (610, 340 + breath * 0.4)
    near_knee = lerp_pt(ankle, hip, 0.50)
    far_knee = (near_knee[0] - 4, near_knee[1] - 3)
    near_elbow = (564, FLOOR_Y - 14)
    near_wrist = (624, FLOOR_Y - 14)
    far_elbow = (572, FLOOR_Y - 18)
    far_wrist = (628, FLOOR_Y - 18)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 430, 220)
        draw_mat(d, 190, 675)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=(ankle[0] - 8, ankle[1] - 3), far_toe=None,
        near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] - 10, FLOOR_Y - 6),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=behind,
        draw_front_props=lambda d: draw_muscle_pulse(d, lerp_pt(hip, shoulder, 0.45), p, r=30),
    )
    return ("Giữ thẳng lưng & siết bụng", p)


def _pose_dead_bug(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    # Two half-cycles: i in 0..11 extends near leg + far arm; i in 12..23 alternates far leg + near arm
    half = N_FRAMES // 2
    if i < half:
        p = ease_cycle(i, half)
        near_leg_ext, far_leg_ext = p, 0.0
        far_arm_ext, near_arm_ext = p, 0.0
        label = "Duỗi tay chân đối xứng (Trái)"
    else:
        p = ease_cycle(i - half, half)
        near_leg_ext, far_leg_ext = 0.0, p
        far_arm_ext, near_arm_ext = 0.0, p
        label = "Đổi bên đối xứng (Phải)"

    hip = (460, FLOOR_Y - 26)
    shoulder = (335, FLOOR_Y - 28)
    head = (288, FLOOR_Y - 34)

    def _leg_pose(base_hip: tuple[float, float], ext: float) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
        k_up = (base_hip[0] + 10, base_hip[1] - 78)
        a_up = (k_up[0] + 74, k_up[1] - 4)
        k_out = (base_hip[0] + 82, base_hip[1] - 14)
        a_out = (base_hip[0] + 162, base_hip[1] - 24)
        k = lerp_pt(k_up, k_out, ext)
        a = lerp_pt(a_up, a_out, ext)
        return k, a, (a[0] + 6, a[1] - 18)

    near_knee, near_ankle, near_toe = _leg_pose(hip, near_leg_ext)
    far_knee, far_ankle, far_toe = _leg_pose((hip[0] - 8, hip[1] - 6), far_leg_ext)

    def _arm_pose(base_sh: tuple[float, float], ext: float) -> tuple[tuple[float, float], tuple[float, float]]:
        ang = lerp(-90, -168, ext)
        e = fk(base_sh, 50, ang)
        w = fk(e, 46, ang - 4)
        return e, w

    near_elbow, near_wrist = _arm_pose(shoulder, near_arm_ext)
    far_elbow, far_wrist = _arm_pose((shoulder[0] - 6, shoulder[1] - 6), far_arm_ext)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 415, 220)
        draw_mat(d, 195, 675)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=far_toe,
        near_knee=near_knee, near_ankle=near_ankle, near_toe=near_toe,
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl, draw_behind_props=behind,
    )
    return (label, ease_cycle(i))


def _pose_bird_dog(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    half = N_FRAMES // 2
    if i < half:
        p = ease_cycle(i, half)
        near_arm_ext, far_leg_ext = p, p
        far_arm_ext, near_leg_ext = 0.0, 0.0
        label = "Duỗi tay phải & chân trái"
    else:
        p = ease_cycle(i - half, half)
        near_arm_ext, far_leg_ext = 0.0, 0.0
        far_arm_ext, near_leg_ext = p, p
        label = "Đổi bên tay trái & chân phải"

    hip = (365, 316)
    shoulder = (500, 310)
    head = (545, 294)

    def _leg(base: tuple[float, float], ext: float, x_off: float) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
        k_down = (base[0] + x_off, FLOOR_Y - 14)
        a_down = (k_down[0] - 80, FLOOR_Y - 14)
        k_ext = fk(base, 84, 176)
        a_ext = fk(k_ext, 80, 178)
        k = lerp_pt(k_down, k_ext, ext)
        a = lerp_pt(a_down, a_ext, ext)
        return k, a, (a[0] - 12, a[1] + 10)

    near_knee, near_ankle, near_toe = _leg(hip, near_leg_ext, -4)
    far_knee, far_ankle, far_toe = _leg((hip[0] - 8, hip[1] - 4), far_leg_ext, -14)

    def _arm(base: tuple[float, float], ext: float, x_off: float) -> tuple[tuple[float, float], tuple[float, float]]:
        e_down = (base[0] + x_off, 376)
        w_down = (base[0] + x_off, FLOOR_Y - 12)
        e_ext = fk(base, 64, -8)
        w_ext = fk(e_ext, 60, -4)
        return lerp_pt(e_down, e_ext, ext), lerp_pt(w_down, w_ext, ext)

    near_elbow, near_wrist = _arm(shoulder, near_arm_ext, 4)
    far_elbow, far_wrist = _arm((shoulder[0] + 8, shoulder[1] - 4), far_arm_ext, 10)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 430, 195)
        draw_mat(d, 200, 675)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=far_toe,
        near_knee=near_knee, near_ankle=near_ankle, near_toe=near_toe,
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl, draw_behind_props=behind,
    )
    return (label, ease_cycle(i))


def _pose_bridge_family(
    draw: ImageDraw.ImageDraw, i: int, hl: set[str], *, mode: str = "glute_bridge"
) -> tuple[str, float]:
    p = ease_cycle(i)
    shoulder = (318, FLOOR_Y - 26)
    head = (268, FLOOR_Y - 32)
    far_ankle = (544, FLOOR_Y - 14)

    if mode == "walkout":
        # Hold glute bridge with constant torso length while heels walk out within real leg reach
        bridge_ang = lerp(-28.0, -21.0, p)
        hip = fk(shoulder, 118.0, bridge_ang)
        near_ankle = (lerp(498.0, 582.0, p), FLOOR_Y - 14.0)
        far_ankle = (lerp(508.0, 572.0, p), FLOOR_Y - 16.0)
        label = "Bước gót ra xa" if i < N_FRAMES // 2 else "Thu gót về cầu mông"
    else:
        hip = (426, lerp(FLOOR_Y - 24, 342, p))
        near_ankle = (534, FLOOR_Y - 12)
        label = "Siết mông trên đỉnh" if p > 0.7 else ("Đẩy hông lên cao" if i < N_FRAMES // 2 else "Hạ hông chậm rãi")

    near_knee, near_ankle = solve_2bone_ik(hip, near_ankle, 88, 86, bend_sign=-1)
    if mode == "single_leg":
        # Extended left/near or far leg raised along torso-hip line
        ext_ang = lerp(-24, -40, p)
        far_knee = fk(hip, 86, ext_ang)
        far_ankle_pt = fk(far_knee, 84, ext_ang - 2)
        far_toe = fk(far_ankle_pt, 20, ext_ang - 75)
        label = "Đẩy hông 1 chân trụ"
    else:
        far_knee, far_ankle_pt = solve_2bone_ik((hip[0] - 6, hip[1] - 4), far_ankle, 88, 86, bend_sign=-1)
        far_toe = (far_ankle_pt[0] + 20, FLOOR_Y - 8)

    if mode == "walkout":
        near_elbow = (shoulder[0] + 56.0, FLOOR_Y - 14.0)
        near_wrist = (near_elbow[0] + 56.0, FLOOR_Y - 12.0)
    else:
        near_elbow = (lerp_pt(shoulder, hip, 0.35)[0], FLOOR_Y - 14)
        near_wrist = (hip[0] + 24, FLOOR_Y - 12)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 435, 225)
        draw_mat(d, 195, 685)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle_pt, far_toe=far_toe,
        near_knee=near_knee, near_ankle=near_ankle, near_toe=(near_ankle[0] + 22, FLOOR_Y - 6),
        far_elbow=(near_elbow[0] - 4, near_elbow[1] - 4), far_wrist=(near_wrist[0] - 4, near_wrist[1] - 4),
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl, draw_behind_props=behind,
    )
    return (label, p)


def _pose_calf_raise(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    p = ease_cycle(i)
    lift = lerp(0, 30, p)
    toe = (470, FLOOR_Y - 6)
    near_ankle = (444, FLOOR_Y - 14 - lift)
    far_ankle = (432, FLOOR_Y - 16 - lift)
    hip = (436, 266 - lift)
    shoulder = (440, 152 - lift)
    head = (444, 114 - lift)
    near_knee, _ = solve_2bone_ik(hip, near_ankle, 88, 86, bend_sign=-1)
    far_knee, _ = solve_2bone_ik((hip[0] - 6, hip[1]), far_ankle, 88, 86, bend_sign=-1)
    near_elbow = fk(shoulder, 52, 86)
    near_wrist = fk(near_elbow, 48, 82)
    far_elbow = fk((shoulder[0] + 4, shoulder[1]), 50, 88)
    far_wrist = fk(far_elbow, 46, 84)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=(toe[0] - 12, FLOOR_Y - 6),
        near_knee=near_knee, near_ankle=near_ankle, near_toe=toe,
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=lambda d: draw_shadow(d, 444, lerp(58, 44, p)),
    )
    return ("Giữ đỉnh bắp chân" if p > 0.72 else ("Nhón gót lên cao" if i < N_FRAMES // 2 else "Hạ gót kiểm soát")), p


def _pose_bench_dip(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    p = ease_cycle(i)
    bench_top = 310
    wrist = (324, bench_top + 4)
    far_wrist = (314, bench_top + 2)
    ankle = (594, FLOOR_Y - 12)
    far_ankle = (580, FLOOR_Y - 14)

    shoulder = (lerp(362, 368, p), lerp(242, 306, p))
    hip = (lerp(388, 392, p), lerp(346, 404, p))
    head = (shoulder[0] + 6, shoulder[1] - 34)
    near_knee, _ = solve_2bone_ik(hip, ankle, 108, 96, bend_sign=-1)
    far_knee, _ = solve_2bone_ik((hip[0] - 6, hip[1] - 3), far_ankle, 108, 96, bend_sign=-1)
    near_elbow, _ = solve_2bone_ik(shoulder, wrist, 54, 52, bend_sign=1)
    far_elbow, _ = solve_2bone_ik((shoulder[0] - 6, shoulder[1] - 4), far_wrist, 54, 52, bend_sign=1)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 470, 170)
        draw_bench(d, 220, 344, bench_top, FLOOR_Y)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=(far_ankle[0] + 18, FLOOR_Y - 22),
        near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] + 20, FLOOR_Y - 20),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=wrist,
        highlights=hl, draw_behind_props=behind,
    )
    return ("Hạ hông gập khuỷu" if i < N_FRAMES // 2 else "Đẩy tay sau lên"), p


def _pose_jumping_jack(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    p = ease_cycle(i)
    bounce = math.sin(math.pi * p) * 16.0
    pelvis = (W2 * 0.5, 272 - bounce)
    chest = (W2 * 0.5, 182 - bounce)
    head = (W2 * 0.5, 134 - bounce)

    spread_x = lerp(18, 72, p)
    knee_x = lerp(18, 46, p)
    ankle_y = FLOOR_Y - 12 - bounce
    left_hip, right_hip = (pelvis[0] - 18, pelvis[1]), (pelvis[0] + 18, pelvis[1])
    left_knee = (pelvis[0] - knee_x, lerp(356, 352, p) - bounce)
    right_knee = (pelvis[0] + knee_x, lerp(356, 352, p) - bounce)
    left_ankle = (pelvis[0] - spread_x, ankle_y)
    right_ankle = (pelvis[0] + spread_x, ankle_y)

    left_sh = (chest[0] - 28, chest[1] - 12)
    right_sh = (chest[0] + 28, chest[1] - 12)
    # Left arm sweeps down->left->overhead; Right arm down->right->overhead
    r_ang = lerp(78, -66, p)
    l_ang = 180 - r_ang
    l_el = fk(left_sh, 54, l_ang)
    l_wr = fk(l_el, 50, l_ang + 8)
    r_el = fk(right_sh, 54, r_ang)
    r_wr = fk(r_el, 50, r_ang - 8)

    draw_shadow(draw, W2 * 0.5, lerp(52, 86, p))
    draw_front_figure(
        draw,
        pelvis=pelvis, chest_center=chest, head=head,
        left_hip=left_hip, right_hip=right_hip,
        left_knee=left_knee, right_knee=right_knee,
        left_ankle=left_ankle, right_ankle=right_ankle,
        left_shoulder=left_sh, right_shoulder=right_sh,
        left_elbow=l_el, right_elbow=r_el,
        left_wrist=l_wr, right_wrist=r_wr,
        highlights=hl,
    )
    return ("Bật dang tay chân" if i < N_FRAMES // 2 else "Thu về nhịp nhàng"), p


def _pose_march_in_place(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    # Full continuous cycle: near knee drives high first half, far knee second half
    phase = 2.0 * math.pi * i / N_FRAMES
    lift_near = max(0.0, math.sin(phase))
    lift_far = max(0.0, -math.sin(phase))

    hip = (435, 274 - (lift_near + lift_far) * 6)
    shoulder = (442, 162 - (lift_near + lift_far) * 6)
    head = (448, 124 - (lift_near + lift_far) * 6)

    def _march_leg(lift: float, x_off: float) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
        k_stand = (hip[0] + 10 + x_off, 358)
        a_stand = (hip[0] + 4 + x_off, FLOOR_Y - 12)
        k_high = (hip[0] + 74, hip[1] - 12)
        a_high = (k_high[0] + 4, k_high[1] + 74)
        k = lerp_pt(k_stand, k_high, lift)
        a = lerp_pt(a_stand, a_high, lift)
        return k, a, (a[0] + 24, a[1] + 8)

    near_knee, near_ankle, near_toe = _march_leg(lift_near, 4)
    far_knee, far_ankle, far_toe = _march_leg(lift_far, -12)

    swing = math.sin(phase)
    near_arm_ang = lerp(88, 38, max(0.0, -swing)) if swing < 0 else lerp(88, 130, swing)
    far_arm_ang = lerp(88, 38, max(0.0, swing)) if swing > 0 else lerp(88, 130, -swing)
    near_elbow = fk(shoulder, 50, near_arm_ang)
    near_wrist = fk(near_elbow, 46, near_arm_ang - 68)
    far_elbow = fk((shoulder[0] + 4, shoulder[1] - 2), 48, far_arm_ang)
    far_wrist = fk(far_elbow, 44, far_arm_ang - 68)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=far_toe,
        near_knee=near_knee, near_ankle=near_ankle, near_toe=near_toe,
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=lambda d: draw_shadow(d, 442, 68),
    )
    return ("Nâng gối đều nhịp", ease_cycle(i))


def _pose_lunge_family(
    draw: ImageDraw.ImageDraw, i: int, hl: set[str], *, split: bool = False
) -> tuple[str, float]:
    p = ease_cycle(i)
    if split:
        hip = (435, lerp(290, 355, p))
        front_ankle = (520, FLOOR_Y - 12)
        back_ankle = (340, FLOOR_Y - 16)
        label = "Hạ gối sau 90°" if i < N_FRAMES // 2 else "Đạp chân trước đứng lên"
    else:
        hip = (lerp(440, 415, p), lerp(276, 352, p))
        front_ankle = (lerp(450, 495, p), FLOOR_Y - 12)
        back_ankle = (lerp(436, 315, p), FLOOR_Y - 14 - p * 8)
        label = "Bước lùi hạ hông" if i < N_FRAMES // 2 else "Thu chân đứng thẳng"

    shoulder = (hip[0] + lerp(6, 14, p), hip[1] - 110)
    head = (shoulder[0] + 8, shoulder[1] - 34)
    near_knee, _ = solve_2bone_ik(hip, front_ankle, 88, 86, bend_sign=-1)
    far_knee, _ = solve_2bone_ik((hip[0] - 8, hip[1]), back_ankle, 88, 86, bend_sign=-1)
    near_elbow = fk(shoulder, 50, lerp(88, 108, p))
    near_wrist = fk(near_elbow, 44, lerp(80, 46, p))
    far_elbow = fk((shoulder[0] + 4, shoulder[1]), 48, lerp(86, 60, p))
    far_wrist = fk(far_elbow, 44, lerp(76, 20, p))

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=back_ankle, far_toe=(back_ankle[0] + 18, FLOOR_Y - 4),
        near_knee=near_knee, near_ankle=front_ankle, near_toe=(front_ankle[0] + 24, FLOOR_Y - 4),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=lambda d: draw_shadow(d, 425, lerp(62, 118, p)),
    )
    return (label, p)


def _pose_superman(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    p = ease_cycle(i)
    hip = (412, FLOOR_Y - 24)
    shoulder = (518, lerp(FLOOR_Y - 24, 386, p))
    head = (558, lerp(FLOOR_Y - 28, 368, p))

    near_knee = fk(hip, 74, lerp(180, 198, p))
    near_ankle = fk(near_knee, 72, lerp(180, 204, p))
    far_knee = fk((hip[0] - 6, hip[1] - 4), 72, lerp(180, 196, p))
    far_ankle = fk(far_knee, 70, lerp(180, 202, p))

    near_elbow = fk(shoulder, 56, lerp(0, -24, p))
    near_wrist = fk(near_elbow, 50, lerp(0, -28, p))
    far_elbow = fk((shoulder[0] + 4, shoulder[1] - 4), 54, lerp(0, -22, p))
    far_wrist = fk(far_elbow, 48, lerp(0, -26, p))

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 430, 210)
        draw_mat(d, 195, 680)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=(far_ankle[0] - 10, far_ankle[1] + 16),
        near_knee=near_knee, near_ankle=near_ankle, near_toe=(near_ankle[0] - 10, near_ankle[1] + 16),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl, draw_behind_props=behind,
    )
    return ("Nâng tay chân giữ tĩnh" if p > 0.65 else ("Siết lưng nâng người" if i < N_FRAMES // 2 else "Hạ chậm về thảm")), p


def _pose_front_upper(
    draw: ImageDraw.ImageDraw, i: int, hl: set[str], *, variant: str
) -> tuple[str, float]:
    p = ease_cycle(i)
    pelvis = (W2 * 0.5, 276)
    chest = (W2 * 0.5, 184)
    head = (W2 * 0.5, 134)
    left_hip, right_hip = (pelvis[0] - 20, pelvis[1]), (pelvis[0] + 20, pelvis[1])
    left_knee, right_knee = (left_hip[0] - 6, 358), (right_hip[0] + 6, 358)
    left_ankle, right_ankle = (left_hip[0] - 10, FLOOR_Y - 12), (right_hip[0] + 10, FLOOR_Y - 12)
    left_sh, right_sh = (chest[0] - 30, chest[1] - 12), (chest[0] + 30, chest[1] - 12)

    if variant == "w_raise":
        # Upper arms lift symmetrically from relaxed sides (+74 deg) to W-shape (+34 deg);
        # forearms mirror via (180 - r_f) so both arms swing outward and up into a crisp "W".
        r_u = lerp(74, 34, p)
        l_u = 180 - r_u
        r_el = fk(right_sh, 54, r_u)
        l_el = fk(left_sh, 54, l_u)
        r_f = lerp(64, -64, p)
        l_f = 180 - r_f
        r_wr = fk(r_el, 50, r_f)
        l_wr = fk(l_el, 50, l_f)
        props = None
        label = "Ép bả vai tạo chữ W" if p > 0.6 else ("Nâng tay chữ W" if i < N_FRAMES // 2 else "Hạ tay kiểm soát")
    elif variant == "band_pull_apart":
        r_u = lerp(24, 2, p)
        l_u = 180 - r_u
        r_el = fk(right_sh, 54, lerp(62, 6, p))
        l_el = fk(left_sh, 54, lerp(118, 174, p))
        r_wr = (chest[0] + lerp(48, 132, p), chest[1] + 6)
        l_wr = (chest[0] - lerp(48, 132, p), chest[1] + 6)
        props = lambda d: draw_band(d, [l_wr, r_wr])
        label = "Kéo giãn dây ngang ngực" if i < N_FRAMES // 2 else "Thu dây từ từ"
    else:
        raise ValueError(variant)

    draw_shadow(draw, W2 * 0.5, 60)
    draw_front_figure(
        draw,
        pelvis=pelvis, chest_center=chest, head=head,
        left_hip=left_hip, right_hip=right_hip,
        left_knee=left_knee, right_knee=right_knee,
        left_ankle=left_ankle, right_ankle=right_ankle,
        left_shoulder=left_sh, right_shoulder=right_sh,
        left_elbow=l_el, right_elbow=r_el,
        left_wrist=l_wr, right_wrist=r_wr,
        highlights=hl,
        draw_front_props=props,
    )
    return (label, p)


def _pose_band_side(
    draw: ImageDraw.ImageDraw, i: int, hl: set[str], *, variant: str
) -> tuple[str, float]:
    p = ease_cycle(i)
    anchor: tuple[float, float]
    hip = (410, 276)
    shoulder = (416, 162)
    head = (422, 122)
    near_ankle = (420, FLOOR_Y - 12)
    far_ankle = (402, FLOOR_Y - 14)

    if variant == "triceps":
        # Overhead band anchor on right/above, elbows pinned at ribs, forearms press down
        shoulder = (426, 164)
        head = (432, 124)
        anchor = (552, 86)
        near_elbow = fk(shoulder, 52, 86)
        far_elbow = fk((shoulder[0] + 4, shoulder[1] - 2), 50, 86)
        ang_f = lerp(-28, 72, p)
        near_wrist = fk(near_elbow, 50, ang_f)
        far_wrist = fk(far_elbow, 48, ang_f - 4)
        label = "Duỗi thẳng tay sau" if i < N_FRAMES // 2 else "Co cẳng tay kiểm soát"
    elif variant == "row":
        hip = (374, 286)
        shoulder = (408, 178)
        head = (422, 138)
        anchor = (650, 212)
        near_elbow = lerp_pt(fk(shoulder, 56, 20), fk(shoulder, 56, 118), p)
        far_elbow = lerp_pt(fk((shoulder[0] + 6, shoulder[1] - 4), 54, 18), fk((shoulder[0] + 6, shoulder[1] - 4), 54, 116), p)
        near_wrist = fk(near_elbow, 52, lerp(16, 26, p))
        far_wrist = fk(far_elbow, 50, lerp(14, 24, p))
        label = "Kéo cùi chỏ về hông" if i < N_FRAMES // 2 else "Duỗi tay chậm rãi"
    elif variant == "face_pull":
        hip = (382, 278)
        shoulder = (394, 166)
        head = (400, 126)
        anchor = (654, 132)
        near_elbow = lerp_pt(fk(shoulder, 54, -8), (shoulder[0] + 18, shoulder[1] - 26), p)
        far_elbow = lerp_pt(fk((shoulder[0] + 6, shoulder[1] - 4), 52, -10), (shoulder[0] + 24, shoulder[1] - 32), p)
        near_wrist = lerp_pt(fk(near_elbow, 50, -6), (head[0] + 36, head[1] + 6), p)
        far_wrist = lerp_pt(fk(far_elbow, 48, -8), (head[0] + 40, head[1] - 2), p)
        label = "Kéo dây về ngang trán" if i < N_FRAMES // 2 else "Trả tay có kiểm soát"
    elif variant == "biceps_curl":
        anchor = (424, FLOOR_Y - 8)
        near_elbow = fk(shoulder, 52, 86)
        far_elbow = fk((shoulder[0] + 4, shoulder[1] - 2), 50, 86)
        ang_f = lerp(74, -68, p)
        near_wrist = fk(near_elbow, 50, ang_f)
        far_wrist = fk(far_elbow, 48, ang_f - 4)
        label = "Cuộn dây gập bắp tay" if i < N_FRAMES // 2 else "Duỗi hạ dây chậm"
    elif variant == "self_curl":
        anchor = (0, 0)
        near_elbow = fk(shoulder, 52, 82)
        ang_f = lerp(66, -66, p)
        near_wrist = fk(near_elbow, 50, ang_f)
        # Opposite hand meets & presses wrist to apply self-resistance
        far_elbow = fk((shoulder[0] + 4, shoulder[1] - 2), 52, lerp(60, 26, p))
        far_wrist = (near_wrist[0] + 6, near_wrist[1] - 4)
        label = "Siết tay trước đối kháng" if i < N_FRAMES // 2 else "Hạ tay giữ lực cản"
    else:
        raise ValueError(variant)

    near_knee, _ = solve_2bone_ik(hip, near_ankle, 88, 86, bend_sign=-1)
    far_knee, _ = solve_2bone_ik((hip[0] - 8, hip[1] - 2), far_ankle, 88, 86, bend_sign=-1)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 412, 68)
        if variant in {"triceps", "row", "face_pull"}:
            d.ellipse([anchor[0] - 8, anchor[1] - 8, anchor[0] + 8, anchor[1] + 8], fill=AMBER, outline=(254, 243, 199), width=2)

    def front(d: ImageDraw.ImageDraw) -> None:
        if variant == "self_curl":
            return
        if variant == "biceps_curl":
            draw_band(d, [anchor, near_wrist])
        else:
            draw_band(d, [anchor, near_wrist])

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=far_ankle, far_toe=(far_ankle[0] + 22, FLOOR_Y - 6),
        near_knee=near_knee, near_ankle=near_ankle, near_toe=(near_ankle[0] + 26, FLOOR_Y - 4),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=behind,
        draw_front_props=front,
    )
    return (label, p)


def _pose_side_plank(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    p = ease_cycle(i)
    breath = math.sin(2.0 * math.pi * i / N_FRAMES) * 3.0
    ankle = (625, FLOOR_Y - 18)
    hip = (456, 362 + breath)
    shoulder = (312, 336 + breath * 0.6)
    head = (266, 326 + breath * 0.4)
    near_knee = lerp_pt(ankle, hip, 0.50)
    far_knee = (near_knee[0] + 4, near_knee[1] + 5)

    # Bottom supporting forearm on mat + top arm raised vertically
    far_elbow = (314, FLOOR_Y - 14)
    far_wrist = (260, FLOOR_Y - 14)
    near_elbow = fk(shoulder, 50, -90)
    near_wrist = fk(near_elbow, 46, -90)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 445, 220)
        draw_mat(d, 195, 680)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=(ankle[0] - 4, ankle[1] + 4), far_toe=None,
        near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] + 8, FLOOR_Y - 24),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl,
        draw_behind_props=behind,
        draw_front_props=lambda d: draw_muscle_pulse(d, (hip[0] - 32, hip[1] - 4), p, r=28),
    )
    return ("Siết cơ liên sườn giữ thẳng", p)


def _pose_plank_shoulder_tap(draw: ImageDraw.ImageDraw, i: int, hl: set[str]) -> tuple[str, float]:
    half = N_FRAMES // 2
    if i < half:
        p = ease_cycle(i, half)
        near_tap, far_tap = p, 0.0
        label = "Tay phải chạm vai trái"
    else:
        p = ease_cycle(i - half, half)
        near_tap, far_tap = 0.0, p
        label = "Đổi tay trái chạm vai phải"

    # High plank seen from diagonal side-front so shoulder tap arc reads clearly
    ankle = (232, FLOOR_Y - 14)
    hip = (402, 336)
    shoulder = (564, 304)
    head = (608, 294)
    near_knee = lerp_pt(ankle, hip, 0.50)
    far_knee = (near_knee[0] - 4, near_knee[1] - 4)

    wrist_plant_n = (576, FLOOR_Y - 12)
    wrist_plant_f = (594, FLOOR_Y - 18)
    elbow_plant_n, _ = solve_2bone_ik(shoulder, wrist_plant_n, 64, 62, bend_sign=1)
    elbow_plant_f, _ = solve_2bone_ik((shoulder[0] + 6, shoulder[1] - 6), wrist_plant_f, 64, 62, bend_sign=1)

    tap_target_n = (shoulder[0] - 10, shoulder[1] - 12)
    tap_elbow_n = (shoulder[0] + 34, shoulder[1] + 40)
    near_elbow = lerp_pt(elbow_plant_n, tap_elbow_n, near_tap)
    near_wrist = lerp_pt(wrist_plant_n, tap_target_n, near_tap)

    tap_target_f = (shoulder[0] + 4, shoulder[1] - 16)
    tap_elbow_f = (shoulder[0] + 38, shoulder[1] + 34)
    far_elbow = lerp_pt(elbow_plant_f, tap_elbow_f, far_tap)
    far_wrist = lerp_pt(wrist_plant_f, tap_target_f, far_tap)

    def behind(d: ImageDraw.ImageDraw) -> None:
        draw_shadow(d, 430, 215)
        draw_mat(d, 195, 675)

    draw_side_figure(
        draw,
        hip=hip, shoulder=shoulder, head=head,
        far_knee=far_knee, far_ankle=(ankle[0] - 8, ankle[1] - 4), far_toe=None,
        near_knee=near_knee, near_ankle=ankle, near_toe=(ankle[0] - 12, FLOOR_Y - 4),
        far_elbow=far_elbow, far_wrist=far_wrist,
        near_elbow=near_elbow, near_wrist=near_wrist,
        highlights=hl, draw_behind_props=behind,
    )
    return (label, ease_cycle(i))


POSE_DISPATCH = {
    "squat": lambda d, i, hl: _pose_squat(d, i, hl, chair=False),
    "chair_squat": lambda d, i, hl: _pose_squat(d, i, hl, chair=True),
    "push_up": lambda d, i, hl: _pose_push_up_family(d, i, hl, variant="standard"),
    "knee_push_up": lambda d, i, hl: _pose_push_up_family(d, i, hl, variant="knee"),
    "wall_push_up": lambda d, i, hl: _pose_push_up_family(d, i, hl, variant="wall"),
    "incline_push_up": lambda d, i, hl: _pose_push_up_family(d, i, hl, variant="incline"),
    "plank": _pose_plank,
    "dead_bug": _pose_dead_bug,
    "bird_dog": _pose_bird_dog,
    "glute_bridge": lambda d, i, hl: _pose_bridge_family(d, i, hl, mode="glute_bridge"),
    "hamstring_walkout": lambda d, i, hl: _pose_bridge_family(d, i, hl, mode="walkout"),
    "single_leg_bridge": lambda d, i, hl: _pose_bridge_family(d, i, hl, mode="single_leg"),
    "calf_raise": _pose_calf_raise,
    "bench_dip": _pose_bench_dip,
    "band_triceps": lambda d, i, hl: _pose_band_side(d, i, hl, variant="triceps"),
    "band_row": lambda d, i, hl: _pose_band_side(d, i, hl, variant="row"),
    "band_face_pull": lambda d, i, hl: _pose_band_side(d, i, hl, variant="face_pull"),
    "band_biceps_curl": lambda d, i, hl: _pose_band_side(d, i, hl, variant="biceps_curl"),
    "self_resisted_curl": lambda d, i, hl: _pose_band_side(d, i, hl, variant="self_curl"),
    "superman": _pose_superman,
    "jumping_jack": _pose_jumping_jack,
    "march_in_place": _pose_march_in_place,
    "reverse_lunge": lambda d, i, hl: _pose_lunge_family(d, i, hl, split=False),
    "split_squat": lambda d, i, hl: _pose_lunge_family(d, i, hl, split=True),
    "standing_w_raise": lambda d, i, hl: _pose_front_upper(d, i, hl, variant="w_raise"),
    "band_pull_apart": lambda d, i, hl: _pose_front_upper(d, i, hl, variant="band_pull_apart"),
    "side_plank": _pose_side_plank,
    "plank_shoulder_tap": _pose_plank_shoulder_tap,
}


def _draw_hud(draw: ImageDraw.ImageDraw, phase_label: str, muscle_label: str, progress: float) -> None:
    # Top-left phase pill
    bbox = draw.textbbox((0, 0), phase_label, font=FONT_BOLD)
    pw = (bbox[2] - bbox[0]) + 52
    draw.rounded_rectangle([20, 16, 20 + pw, 58], radius=20, fill=(13, 24, 44), outline=(45, 76, 120), width=2)
    draw.ellipse([34, 32, 44, 42], fill=EMERALD)
    draw.text((54, 23), phase_label, font=FONT_BOLD, fill=(238, 246, 255))

    # Top-right primary muscle badge
    mbbox = draw.textbbox((0, 0), muscle_label, font=FONT_SMALL)
    mw = (mbbox[2] - mbbox[0]) + 32
    mx = W2 - 20 - mw
    draw.rounded_rectangle([mx, 16, W2 - 20, 56], radius=19, fill=(12, 54, 80), outline=CYAN, width=2)
    draw.text((mx + 16, 24), muscle_label, font=FONT_SMALL, fill=(186, 230, 253))

    # Bottom rep progress bar
    bar_y1, bar_y2 = H2 - 14, H2 - 6
    draw.rounded_rectangle([26, bar_y1, W2 - 26, bar_y2], radius=4, fill=(22, 34, 58))
    fill_w = max(12, int((W2 - 52) * max(0.02, min(1.0, progress))))
    draw.rounded_rectangle([26, bar_y1, 26 + fill_w, bar_y2], radius=4, fill=CYAN if progress < 0.7 else EMERALD)


def render_exercise_gif(ex: dict) -> Path:
    eid = ex["id"]
    builder = POSE_DISPATCH.get(eid)
    if builder is None:
        raise KeyError(f"Missing pose animation builder for exercise: {eid}")

    highlights = set(ex.get("primary_muscles", []))
    primary_vi = " · ".join(MUSCLE_VI.get(m, m) for m in ex.get("primary_muscles", [])[:2])

    rgb_frames: list[Image.Image] = []
    for idx in range(N_FRAMES):
        canvas = STUDIO_BG.copy()
        draw = ImageDraw.Draw(canvas)
        phase_label, progress = builder(draw, idx, highlights)
        _draw_hud(draw, phase_label, primary_vi, progress)
        small = canvas.resize((OUT_W, OUT_H), resample=Image.Resampling.LANCZOS)
        rgb_frames.append(small)

    shared_palette = _build_shared_palette([rgb_frames[0], rgb_frames[N_FRAMES // 2], rgb_frames[N_FRAMES // 4]])
    frames = [
        f.quantize(palette=shared_palette, dither=Image.Dither.NONE)
        for f in rgb_frames
    ]

    ASSETS_EX_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ASSETS_EX_DIR / f"{eid}.gif"
    frames[0].save(
        out_path,
        save_all=True,
        append_images=frames[1:],
        duration=FRAME_DURATION_MS,
        loop=0,
        optimize=True,
    )
    return out_path


def main() -> None:
    only_ids = set(sys.argv[1:])
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    exercises = data["exercises"]
    total_bytes = 0
    rendered_count = 0
    for ex in exercises:
        if only_ids and ex["id"] not in only_ids:
            continue
        out = render_exercise_gif(ex)
        size = out.stat().st_size
        total_bytes += size
        rendered_count += 1
        ex["media_gif"] = f"assets/exercises/{ex['id']}.gif"
        print(f"Generated {ex['media_gif']:38s} ({size / 1024:.1f} KB)")

    if not only_ids:
        CATALOG_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"\nDone: {rendered_count} GIFs, total {total_bytes / 1024:.1f} KB")


if __name__ == "__main__":
    main()
