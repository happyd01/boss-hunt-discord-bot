"""
canvas.py — Pillow วาดตารางบอสเป็น PNG
รูปบอสใหญ่ซ้ายมือ + ข้อมูลขวา + spacer คั่นแถว + แถบสีสถานะ
"""

import io
import json
import os
from datetime import datetime, timezone, timedelta
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = os.path.dirname(__file__)

# โหลด config
with open(os.path.join(BASE_DIR, "config.json"), "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

CANVAS = CONFIG["canvas"]
W = CANVAS["width"]
CARD_H = CANVAS["card_height"]
IMG_W = CANVAS["image_width"]
SPACER_H = CANVAS["spacer_height"]
ACCENT_W = CANVAS["accent_width"]

# สี
BG = CANVAS["bg_color"]
SPACER_COL = CANVAS["spacer_color"]
TEXT_COL = CANVAS["text_color"]
LABEL_COL = CANVAS["label_color"]
GREEN = CANVAS["green"]
ORANGE = CANVAS["orange"]
GRAY = CANVAS["gray"]


def hex_to_rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


# ============================================================
# ฟอนต์ — ใช้ DejaVu สำหรับ Latin + NotoSansThai สำหรับไทย
# ============================================================

def _find_font(paths: list, size: int) -> ImageFont.FreeTypeFont:
    for fp in paths:
        if os.path.exists(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def load_font_latin(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """ฟอนต์สำหรับ English/ตัวเลข"""
    paths = [
        os.path.join(BASE_DIR, "fonts", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    return _find_font(paths, size)


def load_font_thai(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """ฟอนต์สำหรับภาษาไทย"""
    paths = [
        os.path.join(BASE_DIR, "fonts", "NotoSansThai-Bold.ttf" if bold else "NotoSansThai-Regular.ttf"),
        "/usr/share/fonts/truetype/noto/NotoSansThai-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf",
    ]
    return _find_font(paths, size)


def is_thai(text: str) -> bool:
    """เช็คว่ามีตัวอักษรไทยไหม"""
    return any("\u0e00" <= c <= "\u0e7f" for c in text)


def get_font(size: int, bold: bool = False, text: str = "") -> ImageFont.FreeTypeFont:
    """เลือกฟอนต์ตามภาษา"""
    if is_thai(text):
        return load_font_thai(size, bold)
    return load_font_latin(size, bold)


def draw_text_auto(draw: ImageDraw.Draw, xy: tuple, text: str, fill, size: int = 14, bold: bool = False, font=None):
    """วาดข้อความ — แยก segment ไทย/อังกฤษ ใช้ฟอนต์ต่างกัน"""
    if font:
        draw.text(xy, text, fill=fill, font=font)
        return

    # แบ่ง text เป็น segments ตามภาษา
    x, y = xy
    segments = []
    current = ""
    current_is_thai = None

    for ch in text:
        ch_thai = "\u0e00" <= ch <= "\u0e7f"
        if current_is_thai is None:
            current_is_thai = ch_thai
        if ch_thai != current_is_thai:
            segments.append((current, current_is_thai))
            current = ""
            current_is_thai = ch_thai
        current += ch
    if current:
        segments.append((current, current_is_thai))

    for seg_text, seg_thai in segments:
        if seg_thai:
            f = load_font_thai(size, bold)
        else:
            f = load_font_latin(size, bold)
        draw.text((x, y), seg_text, fill=fill, font=f)
        bbox = draw.textbbox((0, 0), seg_text, font=f)
        x += bbox[2] - bbox[0]


def textbbox_auto(draw: ImageDraw.Draw, text: str, size: int = 14, bold: bool = False) -> tuple:
    """คำนวณ bounding box ของข้อความ mixed language"""
    total_w = 0
    max_h = 0
    segments = []
    current = ""
    current_is_thai = None
    for ch in text:
        ch_thai = "\u0e00" <= ch <= "\u0e7f"
        if current_is_thai is None:
            current_is_thai = ch_thai
        if ch_thai != current_is_thai:
            segments.append((current, current_is_thai))
            current = ""
            current_is_thai = ch_thai
        current += ch
    if current:
        segments.append((current, current_is_thai))

    for seg_text, seg_thai in segments:
        f = load_font_thai(size, bold) if seg_thai else load_font_latin(size, bold)
        bbox = draw.textbbox((0, 0), seg_text, font=f)
        total_w += bbox[2] - bbox[0]
        max_h = max(max_h, bbox[3] - bbox[1])

    return (0, 0, total_w, max_h)


# Pre-load fonts
FONT_NAME_EN = load_font_latin(16, bold=True)
FONT_NAME_TH = load_font_thai(16, bold=True)
FONT_STATUS = load_font_thai(11, bold=True)
FONT_LABEL_TH = load_font_thai(10)
FONT_LABEL_EN = load_font_latin(10)
FONT_VALUE_EN = load_font_latin(14, bold=True)
FONT_VALUE_TH = load_font_thai(14, bold=True)
FONT_SMALL_TH = load_font_thai(10)
FONT_SMALL_EN = load_font_latin(10)


def get_boss_status(boss_data: dict, kill_info: dict | None, now_utc: datetime) -> dict:
    """
    คำนวณสถานะบอส
    Returns: {status, spawn_utc, time_diff, color, status_text}
    """
    respawn_min = boss_data["respawn_minutes"]

    if kill_info is None:
        return {
            "status": "nodata",
            "spawn_utc": None,
            "time_diff": None,
            "color": GRAY,
            "status_text": "ไม่มีข้อมูล",
        }

    killed_at = datetime.fromisoformat(kill_info["killed_at_utc"])
    if killed_at.tzinfo is None:
        killed_at = killed_at.replace(tzinfo=timezone.utc)

    spawn_utc = killed_at + timedelta(minutes=respawn_min)
    diff = spawn_utc - now_utc

    if diff.total_seconds() <= 0:
        # เกิดแล้ว
        elapsed = now_utc - spawn_utc
        return {
            "status": "ready",
            "spawn_utc": spawn_utc,
            "time_diff": elapsed,
            "color": GREEN,
            "status_text": "เกิดแล้ว!",
        }
    elif diff.total_seconds() <= 6 * 3600:
        # ใกล้เกิด (ภายใน 6 ชม.)
        return {
            "status": "soon",
            "spawn_utc": spawn_utc,
            "time_diff": diff,
            "color": ORANGE,
            "status_text": "ใกล้เกิด",
        }
    else:
        return {
            "status": "wait",
            "spawn_utc": spawn_utc,
            "time_diff": diff,
            "color": GRAY,
            "status_text": "รอ",
        }


def format_time_diff(td: timedelta) -> str:
    """แปลง timedelta เป็นข้อความ เช่น '4 ชม. 7 น.' หรือ '1 วัน 17 ชม.'"""
    total_sec = int(td.total_seconds())
    if total_sec < 0:
        total_sec = abs(total_sec)

    days = total_sec // 86400
    hours = (total_sec % 86400) // 3600
    mins = (total_sec % 3600) // 60

    if days > 0:
        return f"{days} วัน {hours} ชม."
    elif hours > 0:
        return f"{hours} ชม. {mins} น."
    else:
        return f"{mins} นาที"


def format_utc_to_tz(utc_dt: datetime, offset_hours: int) -> str:
    """แปลง UTC เป็นเวลา timezone ที่กำหนด"""
    tz = timezone(timedelta(hours=offset_hours))
    local = utc_dt.astimezone(tz)
    return local.strftime("%H:%M")


def load_boss_image(image_path: str) -> Image.Image | None:
    """โหลดรูปบอสจากไฟล์"""
    full_path = os.path.join(BASE_DIR, image_path)
    if os.path.exists(full_path):
        img = Image.open(full_path).convert("RGBA")
        # resize ให้พอดี
        img = img.resize((IMG_W - ACCENT_W, CARD_H), Image.LANCZOS)
        return img
    return None


def create_placeholder_image(text: str = "BOSS\nIMAGE") -> Image.Image:
    """สร้าง placeholder ถ้าไม่มีรูป"""
    img = Image.new("RGBA", (IMG_W - ACCENT_W, CARD_H), hex_to_rgb("#2a2b2f"))
    draw = ImageDraw.Draw(img)
    font = load_font_latin(11)
    # วาด pattern
    for i in range(0, IMG_W, 16):
        for j in range(0, CARD_H, 16):
            if (i + j) % 32 == 0:
                draw.rectangle([i, j, i+8, j+8], fill=hex_to_rgb("#35363a"))

    # วาดข้อความ
    bbox = draw.multiline_textbbox((0, 0), text, font=font, align="center")
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = ((IMG_W - ACCENT_W) - tw) // 2
    y = (CARD_H - th) // 2
    draw.multiline_text((x, y), text, fill=hex_to_rgb("#6d6f78"), font=font, align="center")
    return img


def draw_status_badge(draw: ImageDraw.Draw, x: int, y: int, text: str, color: str):
    """วาด badge สถานะ (pill shape)"""
    font = FONT_STATUS
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 8, 3
    rx, ry = x, y
    rw, rh = tw + pad_x * 2, th + pad_y * 2

    # วาด rounded rect
    rgb = hex_to_rgb(color)
    bg_color = (rgb[0], rgb[1], rgb[2], 180)

    # Badge background
    badge_img = Image.new("RGBA", (rw, rh), (0, 0, 0, 0))
    badge_draw = ImageDraw.Draw(badge_img)
    badge_draw.rounded_rectangle([0, 0, rw-1, rh-1], radius=8, fill=bg_color)
    badge_draw.text((pad_x, pad_y - 1), text, fill=(255, 255, 255), font=font)

    return badge_img, rw, rh


def render_boss_table(
    bosses: dict,
    kills: dict,
    tz_offset: int = 7,
    tz_label: str = "TH",
) -> io.BytesIO:
    """
    วาดตารางบอสทั้งหมดเป็น PNG

    Args:
        bosses: dict จาก bosses.json
        kills: dict จาก database.get_all_kills()
        tz_offset: UTC offset ของ timezone ที่แสดง
        tz_label: label timezone (TH, PH, RU)

    Returns:
        BytesIO ของ PNG image
    """
    now_utc = datetime.now(timezone.utc)

    # คำนวณสถานะแต่ละบอส + เรียงลำดับ
    boss_list = []
    for boss_id, boss_data in bosses.items():
        kill_info = kills.get(boss_id)
        status = get_boss_status(boss_data, kill_info, now_utc)
        boss_list.append({
            "id": boss_id,
            "data": boss_data,
            "kill": kill_info,
            "status": status,
        })

    # เรียงลำดับ: เกิดแล้ว > ใกล้เกิด > รอ > ไม่มีข้อมูล
    order = {"ready": 0, "soon": 1, "wait": 2, "nodata": 3}
    def sort_key(b):
        o = order.get(b["status"]["status"], 99)
        if b["status"]["spawn_utc"]:
            return (o, b["status"]["spawn_utc"].timestamp())
        return (o, float("inf"))
    boss_list.sort(key=sort_key)

    # คำนวณขนาดรูป
    n = len(boss_list)
    total_h = n * CARD_H + (n - 1) * SPACER_H
    img = Image.new("RGBA", (W, total_h), hex_to_rgb(BG))
    draw = ImageDraw.Draw(img)

    y = 0
    for i, boss in enumerate(boss_list):
        bd = boss["data"]
        st = boss["status"]
        kill = boss["kill"]
        accent_color = hex_to_rgb(st["color"])

        # แถบสีซ้ายสุด
        draw.rectangle([0, y, ACCENT_W - 1, y + CARD_H - 1], fill=accent_color)

        # รูปบอส
        boss_img = load_boss_image(bd.get("image", ""))
        if boss_img:
            img.paste(boss_img, (ACCENT_W, y), boss_img)
        else:
            placeholder = create_placeholder_image(f"BOSS\nIMAGE")
            img.paste(placeholder, (ACCENT_W, y), placeholder)

        # ข้อมูลฝั่งขวา
        info_x = IMG_W + 12
        info_y = y + 10

        # ชื่อบอส (English → DejaVu)
        draw.text((info_x, info_y), bd["name"], fill=hex_to_rgb(TEXT_COL), font=FONT_NAME_EN)
        name_bbox = draw.textbbox((0, 0), bd["name"], font=FONT_NAME_EN)
        name_w = name_bbox[2] - name_bbox[0]

        # Status badge
        badge_img, badge_w, badge_h = draw_status_badge(
            draw, 0, 0, st["status_text"], st["color"]
        )
        badge_x = info_x + name_w + 10
        badge_y = info_y + 2
        img.paste(badge_img, (badge_x, badge_y), badge_img)

        # Stats row
        stats_y = info_y + 28

        # เวลาเปิด (label ไทย, value อังกฤษ)
        draw.text((info_x, stats_y), "เวลาเปิด", fill=hex_to_rgb(LABEL_COL), font=FONT_LABEL_TH)
        if st["spawn_utc"]:
            spawn_str = format_utc_to_tz(st["spawn_utc"], tz_offset)
            val_color = hex_to_rgb(st["color"])
        else:
            spawn_str = "—"
            val_color = hex_to_rgb(GRAY)
        draw.text((info_x, stats_y + 14), spawn_str, fill=val_color, font=FONT_VALUE_EN)

        # เกิดไปแล้ว / จะเกิดอีก
        col2_x = info_x + 90
        if st["status"] == "ready":
            draw.text((col2_x, stats_y), "เกิดไปแล้ว", fill=hex_to_rgb(LABEL_COL), font=FONT_LABEL_TH)
            diff_str = format_time_diff(st["time_diff"])
            draw_text_auto(draw, (col2_x, stats_y + 14), diff_str, fill=hex_to_rgb(GREEN), size=14, bold=True)
        elif st["status"] in ("soon", "wait"):
            draw.text((col2_x, stats_y), "จะเกิดอีก", fill=hex_to_rgb(LABEL_COL), font=FONT_LABEL_TH)
            diff_str = format_time_diff(st["time_diff"])
            draw_text_auto(draw, (col2_x, stats_y + 14), diff_str, fill=hex_to_rgb(st["color"]), size=14, bold=True)
        else:
            draw.text((col2_x, stats_y), "จะเกิดอีก", fill=hex_to_rgb(LABEL_COL), font=FONT_LABEL_TH)
            draw.text((col2_x, stats_y + 14), "—", fill=hex_to_rgb(GRAY), font=FONT_VALUE_EN)

        # Respawn
        col3_x = info_x + 210
        draw.text((col3_x, stats_y), "RESPAWN", fill=hex_to_rgb(LABEL_COL), font=FONT_LABEL_EN)
        respawn_min = bd["respawn_minutes"]
        if respawn_min >= 1440:
            respawn_str = f"ทุก {respawn_min // 1440} วัน"
        else:
            respawn_str = f"ทุก {respawn_min // 60} ชม."
        draw_text_auto(draw, (col3_x, stats_y + 14), respawn_str, fill=hex_to_rgb(TEXT_COL), size=14, bold=True)

        # ผู้บันทึกล่าสุด
        rec_y = stats_y + 36
        if kill:
            rec_text = f"โดย @{kill['recorded_by_name']} {kill.get('recorded_by_tz', '')} · {format_utc_to_tz(datetime.fromisoformat(kill['killed_at_utc']).replace(tzinfo=timezone.utc), tz_offset)}"
            draw_text_auto(draw, (info_x, rec_y), rec_text, fill=hex_to_rgb(LABEL_COL), size=10)
        else:
            draw.text((info_x, rec_y), "ยังไม่มีผู้บันทึก", fill=hex_to_rgb("#4e5058"), font=FONT_SMALL_TH)

        # Spacer
        if i < n - 1:
            spacer_y = y + CARD_H
            draw.rectangle([0, spacer_y, W - 1, spacer_y + SPACER_H - 1], fill=hex_to_rgb(SPACER_COL))

        y += CARD_H + SPACER_H

    # เขียนลง BytesIO
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return buf


# ============================================================
# ทดสอบ standalone
# ============================================================
if __name__ == "__main__":
    with open(os.path.join(BASE_DIR, "bosses.json"), "r", encoding="utf-8") as f:
        bosses = json.load(f)

    # จำลอง kills
    now = datetime.now(timezone.utc)
    fake_kills = {
        "kundun": {
            "boss_id": "kundun",
            "killed_at_utc": (now - timedelta(hours=6, minutes=8)).isoformat(),
            "recorded_by_id": 1,
            "recorded_by_name": "PlayerTH",
            "recorded_by_tz": "TH",
            "recorded_at_utc": now.isoformat(),
        },
        "selupan": {
            "boss_id": "selupan",
            "killed_at_utc": (now - timedelta(hours=8)).isoformat(),
            "recorded_by_id": 2,
            "recorded_by_name": "PlayerPH",
            "recorded_by_tz": "PH",
            "recorded_at_utc": now.isoformat(),
        },
        "medusa": {
            "boss_id": "medusa",
            "killed_at_utc": (now - timedelta(hours=3)).isoformat(),
            "recorded_by_id": 3,
            "recorded_by_name": "PlayerRU",
            "recorded_by_tz": "RU",
            "recorded_at_utc": now.isoformat(),
        },
    }

    buf = render_boss_table(bosses, fake_kills, tz_offset=7, tz_label="TH")
    with open(os.path.join(BASE_DIR, "test_output.png"), "wb") as f:
        f.write(buf.read())
    print("✅ Saved test_output.png")
