"""
bot.py — Discord Boss Timer Bot
ตารางเวลาเกิดบอส + แจ้งเตือน + สร้างเธรด
"""

import json
import os
import asyncio
from datetime import datetime, timezone, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from database import (
    init_db, record_kill, get_kill, get_all_kills,
    reset_kill, set_user_timezone, get_user_timezone
)
from canvas import render_boss_table, get_boss_status, format_utc_to_tz

BASE_DIR = os.path.dirname(__file__)

# โหลด config — อ่านจาก Environment Variables ก่อน (Railway)
# ถ้าไม่มี ENV ให้ fallback อ่านจาก config.json (local dev)
with open(os.path.join(BASE_DIR, "config.json"), "r", encoding="utf-8") as f:
    CONFIG = json.load(f)

# Override ด้วย Environment Variables (ตั้งค่าใน Railway Dashboard)
if os.environ.get("BOT_TOKEN"):
    CONFIG["bot_token"] = os.environ["BOT_TOKEN"]
if os.environ.get("BOSS_TIMER_CHANNEL_ID"):
    CONFIG["boss_timer_channel_id"] = int(os.environ["BOSS_TIMER_CHANNEL_ID"])
if os.environ.get("BOSS_ALERT_CHANNEL_ID"):
    CONFIG["boss_alert_channel_id"] = int(os.environ["BOSS_ALERT_CHANNEL_ID"])

# โหลด bosses
with open(os.path.join(BASE_DIR, "bosses.json"), "r", encoding="utf-8") as f:
    BOSSES = json.load(f)

TZ_MAP = CONFIG["timezones"]
ALERT_BEFORE = CONFIG["alert_before_minutes"]


# ============================================================
# Bot Setup
# ============================================================

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)

# เก็บ message_id ที่ bot ส่งตาราง เพื่อ edit ได้
boss_table_message_id: int | None = None
# เก็บ boss_id ที่แจ้งเตือนไปแล้ว เพื่อไม่แจ้งซ้ำ
alerted_spawns: set = set()


# ============================================================
# Helper Functions
# ============================================================

def get_tz_offset(tz_key: str) -> int:
    return TZ_MAP.get(tz_key, TZ_MAP["TH"])["offset_hours"]

def get_tz_label(tz_key: str) -> str:
    return TZ_MAP.get(tz_key, TZ_MAP["TH"])["label"]

def reload_bosses():
    """โหลด bosses.json ใหม่ (กรณีแก้ไขไฟล์)"""
    global BOSSES
    with open(os.path.join(BASE_DIR, "bosses.json"), "r", encoding="utf-8") as f:
        BOSSES = json.load(f)


async def send_boss_table(channel: discord.TextChannel, tz_key: str = "TH"):
    """ส่งตารางบอสพร้อม Select Menu + Buttons"""
    global boss_table_message_id

    kills = get_all_kills()
    tz_offset = get_tz_offset(tz_key)

    # วาดรูปตาราง
    image_buf = render_boss_table(BOSSES, kills, tz_offset=tz_offset, tz_label=tz_key)
    file = discord.File(image_buf, filename="boss_table.png")

    # สร้าง embed
    tz_label = get_tz_label(tz_key)
    now_local = datetime.now(timezone(timedelta(hours=tz_offset)))

    embed = discord.Embed(
        title="📋 ตารางเวลาเกิดบอส",
        description=f"เรียงตามบอสที่ใกล้เกิดที่สุด · {tz_label} · อัปเดต {now_local.strftime('%H:%M')}",
        color=0x5865F2,
    )
    embed.set_image(url="attachment://boss_table.png")

    # สร้าง View (Select + Buttons)
    view = BossControlView()

    msg = await channel.send(embed=embed, file=file, view=view)
    boss_table_message_id = msg.id
    return msg


async def update_boss_table(message: discord.Message, tz_key: str = "TH"):
    """อัปเดตตารางบอสที่มีอยู่แล้ว (edit message)"""
    kills = get_all_kills()
    tz_offset = get_tz_offset(tz_key)

    image_buf = render_boss_table(BOSSES, kills, tz_offset=tz_offset, tz_label=tz_key)
    file = discord.File(image_buf, filename="boss_table.png")

    tz_label = get_tz_label(tz_key)
    now_local = datetime.now(timezone(timedelta(hours=tz_offset)))

    embed = discord.Embed(
        title="📋 ตารางเวลาเกิดบอส",
        description=f"เรียงตามบอสที่ใกล้เกิดที่สุด · {tz_label} · อัปเดต {now_local.strftime('%H:%M')}",
        color=0x5865F2,
    )
    embed.set_image(url="attachment://boss_table.png")

    view = BossControlView()
    await message.edit(embed=embed, attachments=[file], view=view)


# ============================================================
# Discord UI Components
# ============================================================

class BossSelectMenu(discord.ui.Select):
    """Dropdown เลือกบอส"""

    def __init__(self):
        now_utc = datetime.now(timezone.utc)
        kills = get_all_kills()

        options = []
        boss_list = []
        for boss_id, boss_data in BOSSES.items():
            kill_info = kills.get(boss_id)
            status = get_boss_status(boss_data, kill_info, now_utc)
            boss_list.append((boss_id, boss_data, status))

        # เรียงลำดับเหมือน canvas
        order = {"ready": 0, "soon": 1, "wait": 2, "nodata": 3}
        boss_list.sort(key=lambda b: (order.get(b[2]["status"], 99),
                                       b[2]["spawn_utc"].timestamp() if b[2]["spawn_utc"] else float("inf")))

        emoji_map = {"ready": "🟢", "soon": "🟡", "wait": "⚪", "nodata": "⚪"}

        for boss_id, boss_data, status in boss_list:
            emoji = emoji_map.get(status["status"], "⚪")
            respawn_min = boss_data["respawn_minutes"]
            if respawn_min >= 1440:
                resp_str = f"Respawn {respawn_min // 1440} วัน"
            else:
                resp_str = f"Respawn {respawn_min // 60} ชม."
            options.append(discord.SelectOption(
                label=boss_data["name"],
                value=boss_id,
                description=f"{status['status_text']} · {resp_str}",
                emoji=emoji,
            ))

        super().__init__(
            placeholder="เลือกบอสที่ต้องการจัดการ...",
            options=options,
            custom_id="boss_select",
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        boss_name = BOSSES[selected]["name"]
        await interaction.response.send_message(
            f"เลือก **{boss_name}** แล้ว → กดปุ่มด้านล่างเพื่อทำรายการ",
            ephemeral=True,
        )


class KillTimeModal(discord.ui.Modal, title="⚔️ บันทึกเวลาตาย"):
    """Modal popup กรอกเวลาฆ่าบอส"""

    def __init__(self, boss_id: str, boss_name: str, tz_key: str):
        super().__init__()
        self.boss_id = boss_id
        self.boss_name = boss_name
        self.tz_key = tz_key
        tz_label = get_tz_label(tz_key)

        self.time_input = discord.ui.TextInput(
            label=f"เวลาที่ฆ่า ({tz_label})",
            placeholder="HH:MM (24 ชม.) — ปล่อยว่าง = เวลาปัจจุบัน",
            required=False,
            max_length=5,
        )
        self.date_input = discord.ui.TextInput(
            label="วันที่ (DD/MM)",
            placeholder="ปล่อยว่าง = วันนี้",
            required=False,
            max_length=5,
        )
        self.add_item(self.time_input)
        self.add_item(self.date_input)

    async def on_submit(self, interaction: discord.Interaction):
        tz_offset = get_tz_offset(self.tz_key)
        now_utc = datetime.now(timezone.utc)
        local_tz = timezone(timedelta(hours=tz_offset))
        now_local = now_utc.astimezone(local_tz)

        time_str = self.time_input.value.strip()
        date_str = self.date_input.value.strip()

        try:
            # Parse เวลา
            if time_str:
                parts = time_str.split(":")
                hour, minute = int(parts[0]), int(parts[1])
            else:
                hour, minute = now_local.hour, now_local.minute

            # Parse วันที่
            if date_str:
                dparts = date_str.split("/")
                day, month = int(dparts[0]), int(dparts[1])
                year = now_local.year
            else:
                day, month, year = now_local.day, now_local.month, now_local.year

            # สร้าง datetime ใน timezone ของผู้เล่น
            local_dt = datetime(year, month, day, hour, minute, tzinfo=local_tz)
            # แปลงเป็น UTC
            killed_utc = local_dt.astimezone(timezone.utc)

            # ตรวจสอบว่าไม่ใช่อนาคต
            if killed_utc > now_utc + timedelta(minutes=5):
                await interaction.response.send_message(
                    "❌ เวลาที่กรอกเป็นอนาคต กรุณาตรวจสอบอีกครั้ง",
                    ephemeral=True,
                )
                return

            # บันทึก
            record_kill(
                self.boss_id,
                killed_utc,
                interaction.user.id,
                interaction.user.display_name,
                self.tz_key,
            )

            # แสดงผล
            respawn_min = BOSSES[self.boss_id]["respawn_minutes"]
            spawn_utc = killed_utc + timedelta(minutes=respawn_min)
            spawn_ts = int(spawn_utc.timestamp())

            embed = discord.Embed(
                title=f"✅ บันทึกเรียบร้อย: {self.boss_name}",
                color=0x23a55a,
            )
            embed.add_field(name="⚔️ ผู้บันทึก", value=interaction.user.mention, inline=True)
            embed.add_field(name="🕐 เวลาฆ่า", value=f"<t:{int(killed_utc.timestamp())}:t>", inline=True)
            embed.add_field(name="⏭️ เกิดครั้งถัดไป", value=f"<t:{spawn_ts}:t> (<t:{spawn_ts}:R>)", inline=False)

            await interaction.response.send_message(embed=embed, ephemeral=False)

            # อัปเดตตาราง
            await refresh_table_in_channel(interaction.channel)

        except (ValueError, IndexError):
            await interaction.response.send_message(
                "❌ รูปแบบเวลาไม่ถูกต้อง กรุณากรอก HH:MM เช่น 14:30",
                ephemeral=True,
            )


class ThreadModal(discord.ui.Modal, title="🧵 สร้างเธรด"):
    """Modal สร้างเธรดสำหรับบอส"""

    def __init__(self, boss_id: str, boss_name: str):
        super().__init__()
        self.boss_id = boss_id
        self.boss_name = boss_name

        self.thread_name = discord.ui.TextInput(
            label="ชื่อเธรด",
            default=f"🐉 {boss_name} — เตรียมทีม",
            max_length=100,
        )
        self.thread_msg = discord.ui.TextInput(
            label="ข้อความเริ่มต้น (ไม่บังคับ)",
            placeholder="เช่น รวมพลก่อนเกิด 30 นาที",
            required=False,
            style=discord.TextStyle.paragraph,
        )
        self.add_item(self.thread_name)
        self.add_item(self.thread_msg)

    async def on_submit(self, interaction: discord.Interaction):
        alert_channel_id = CONFIG["boss_alert_channel_id"]
        if alert_channel_id:
            channel = bot.get_channel(alert_channel_id)
        else:
            channel = interaction.channel

        # สร้างข้อความเริ่มต้น
        init_msg = self.thread_msg.value.strip() or f"เธรดสำหรับ {self.boss_name} — พูดคุยเตรียมทีมได้ที่นี่!"

        thread = await channel.create_thread(
            name=self.thread_name.value,
            type=discord.ChannelType.public_thread,
            reason=f"Boss thread: {self.boss_name}",
        )
        await thread.send(init_msg)

        await interaction.response.send_message(
            f"✅ สร้างเธรด {thread.mention} แล้ว!",
            ephemeral=True,
        )


class BossControlView(discord.ui.View):
    """View หลัก: Select Menu + 3 ปุ่ม"""

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(BossSelectMenu())

    @discord.ui.button(label="บันทึกเวลาตาย", style=discord.ButtonStyle.danger, emoji="⚔️", custom_id="btn_kill", row=2)
    async def btn_kill(self, interaction: discord.Interaction, button: discord.ui.Button):
        boss_id = await self._get_selected_boss(interaction)
        if not boss_id:
            return

        tz_key = get_user_timezone(interaction.user.id)
        modal = KillTimeModal(boss_id, BOSSES[boss_id]["name"], tz_key)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="รีเซ็ต", style=discord.ButtonStyle.secondary, emoji="🔄", custom_id="btn_reset", row=2)
    async def btn_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        boss_id = await self._get_selected_boss(interaction)
        if not boss_id:
            return

        view = ResetConfirmView(boss_id)
        embed = discord.Embed(
            title=f"🔄 ยืนยันการรีเซ็ต: {BOSSES[boss_id]['name']} ?",
            description='บอสจะกลับไปสถานะ "ไม่มีข้อมูล" และจะไม่แจ้งเตือนจนกว่าจะบันทึกการฆ่าครั้งถัดไป',
            color=0xda373c,
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(label="สร้างเธรด", style=discord.ButtonStyle.primary, emoji="🧵", custom_id="btn_thread", row=2)
    async def btn_thread(self, interaction: discord.Interaction, button: discord.ui.Button):
        boss_id = await self._get_selected_boss(interaction)
        if not boss_id:
            return

        modal = ThreadModal(boss_id, BOSSES[boss_id]["name"])
        await interaction.response.send_modal(modal)

    async def _get_selected_boss(self, interaction: discord.Interaction) -> str | None:
        """ดึง boss ที่เลือกจาก Select Menu"""
        # Discord ไม่เก็บ state ของ select ข้าม interaction
        # ต้องเช็คจาก message component data
        # Workaround: ใช้บอสตัวแรกในรายการ หรือให้ user เลือก

        # ลองดึงจาก interaction.message.components
        if interaction.message and interaction.message.components:
            for row in interaction.message.components:
                for comp in row.children:
                    if isinstance(comp, discord.SelectMenu) and comp.values:
                        return comp.values[0]

        # ถ้าไม่ได้ → ให้เลือกก่อน
        await interaction.response.send_message(
            "⚠️ กรุณา**เลือกบอสจาก dropdown** ก่อน แล้วกดปุ่มอีกครั้ง",
            ephemeral=True,
        )
        return None


class ResetConfirmView(discord.ui.View):
    """ปุ่มยืนยัน/ยกเลิก การรีเซ็ต"""

    def __init__(self, boss_id: str):
        super().__init__(timeout=30)
        self.boss_id = boss_id

    @discord.ui.button(label="ยืนยันรีเซ็ต", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        reset_kill(self.boss_id)
        boss_name = BOSSES[self.boss_id]["name"]
        await interaction.response.edit_message(
            content=f"✅ รีเซ็ต **{boss_name}** เรียบร้อยแล้ว",
            embed=None, view=None,
        )
        await refresh_table_in_channel(interaction.channel)

    @discord.ui.button(label="ยกเลิก", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="❌ ยกเลิกการรีเซ็ต",
            embed=None, view=None,
        )


# ============================================================
# Select Menu State Workaround
# ============================================================
# Discord ไม่ส่ง select value มาตอนกดปุ่ม
# วิธีแก้: เก็บ state ของ user ไว้ใน memory

user_selected_boss: dict[int, str] = {}  # user_id -> boss_id


class BossSelectMenuV2(discord.ui.Select):
    """Dropdown เลือกบอส (เก็บ state)"""

    def __init__(self):
        now_utc = datetime.now(timezone.utc)
        kills = get_all_kills()

        options = []
        boss_list = []
        for boss_id, boss_data in BOSSES.items():
            kill_info = kills.get(boss_id)
            status = get_boss_status(boss_data, kill_info, now_utc)
            boss_list.append((boss_id, boss_data, status))

        order = {"ready": 0, "soon": 1, "wait": 2, "nodata": 3}
        boss_list.sort(key=lambda b: (order.get(b[2]["status"], 99),
                                       b[2]["spawn_utc"].timestamp() if b[2]["spawn_utc"] else float("inf")))

        emoji_map = {"ready": "🟢", "soon": "🟡", "wait": "⚪", "nodata": "⚪"}

        for boss_id, boss_data, status in boss_list:
            emoji = emoji_map.get(status["status"], "⚪")
            respawn_min = boss_data["respawn_minutes"]
            if respawn_min >= 1440:
                resp_str = f"Respawn {respawn_min // 1440} วัน"
            else:
                resp_str = f"Respawn {respawn_min // 60} ชม."
            options.append(discord.SelectOption(
                label=boss_data["name"],
                value=boss_id,
                description=f"{status['status_text']} · {resp_str}",
                emoji=emoji,
            ))

        super().__init__(
            placeholder="เลือกบอสที่ต้องการจัดการ...",
            options=options,
            custom_id="boss_select_v2",
        )

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        user_selected_boss[interaction.user.id] = selected
        boss_name = BOSSES[selected]["name"]
        await interaction.response.send_message(
            f"✅ เลือก **{boss_name}** แล้ว → กดปุ่มด้านล่างได้เลย",
            ephemeral=True,
        )


class BossControlViewV2(discord.ui.View):
    """View หลัก V2: เก็บ state ของ select"""

    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(BossSelectMenuV2())

    @discord.ui.button(label="บันทึกเวลาตาย", style=discord.ButtonStyle.danger, emoji="⚔️", custom_id="btn_kill_v2", row=2)
    async def btn_kill(self, interaction: discord.Interaction, button: discord.ui.Button):
        boss_id = user_selected_boss.get(interaction.user.id)
        if not boss_id:
            await interaction.response.send_message(
                "⚠️ กรุณา**เลือกบอสจาก dropdown** ก่อน แล้วกดปุ่มอีกครั้ง",
                ephemeral=True,
            )
            return

        tz_key = get_user_timezone(interaction.user.id)
        modal = KillTimeModal(boss_id, BOSSES[boss_id]["name"], tz_key)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="รีเซ็ต", style=discord.ButtonStyle.secondary, emoji="🔄", custom_id="btn_reset_v2", row=2)
    async def btn_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        boss_id = user_selected_boss.get(interaction.user.id)
        if not boss_id:
            await interaction.response.send_message(
                "⚠️ กรุณา**เลือกบอสจาก dropdown** ก่อน แล้วกดปุ่มอีกครั้ง",
                ephemeral=True,
            )
            return

        view = ResetConfirmView(boss_id)
        embed = discord.Embed(
            title=f"🔄 ยืนยันการรีเซ็ต: {BOSSES[boss_id]['name']} ?",
            description='บอสจะกลับไปสถานะ "ไม่มีข้อมูล" และจะไม่แจ้งเตือนจนกว่าจะบันทึกการฆ่าครั้งถัดไป',
            color=0xda373c,
        )
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @discord.ui.button(label="สร้างเธรด", style=discord.ButtonStyle.primary, emoji="🧵", custom_id="btn_thread_v2", row=2)
    async def btn_thread(self, interaction: discord.Interaction, button: discord.ui.Button):
        boss_id = user_selected_boss.get(interaction.user.id)
        if not boss_id:
            await interaction.response.send_message(
                "⚠️ กรุณา**เลือกบอสจาก dropdown** ก่อน แล้วกดปุ่มอีกครั้ง",
                ephemeral=True,
            )
            return

        modal = ThreadModal(boss_id, BOSSES[boss_id]["name"])
        await interaction.response.send_modal(modal)


# ============================================================
# Helper: refresh table
# ============================================================

async def refresh_table_in_channel(channel: discord.abc.Messageable):
    """หาข้อความตารางบอสใน channel แล้ว edit"""
    global boss_table_message_id
    if boss_table_message_id and hasattr(channel, "fetch_message"):
        try:
            msg = await channel.fetch_message(boss_table_message_id)
            await update_boss_table(msg, "TH")
        except discord.NotFound:
            boss_table_message_id = None


# ============================================================
# Background Task: Alert 5 นาทีก่อนเกิด
# ============================================================

@tasks.loop(seconds=30)
async def boss_alert_loop():
    """เช็คทุก 30 วินาที ว่ามีบอสใกล้เกิดหรือยัง"""
    now_utc = datetime.now(timezone.utc)
    kills = get_all_kills()
    alert_channel_id = CONFIG["boss_alert_channel_id"]

    if not alert_channel_id:
        return

    channel = bot.get_channel(alert_channel_id)
    if not channel:
        return

    for boss_id, boss_data in BOSSES.items():
        kill_info = kills.get(boss_id)
        if not kill_info:
            continue

        status = get_boss_status(boss_data, kill_info, now_utc)

        if status["spawn_utc"] is None:
            continue

        time_until = (status["spawn_utc"] - now_utc).total_seconds()

        # แจ้งเตือน 5 นาทีก่อนเกิด
        alert_key = f"{boss_id}_{status['spawn_utc'].isoformat()}"
        if 0 < time_until <= ALERT_BEFORE * 60 and alert_key not in alerted_spawns:
            alerted_spawns.add(alert_key)

            spawn_ts = int(status["spawn_utc"].timestamp())

            # สร้าง embed แจ้งเตือน
            embed = discord.Embed(
                title=f"⚠️ {boss_data['name']} — เกิดในอีก {ALERT_BEFORE} นาที!",
                color=0xda373c,
            )

            # แสดงเวลาทุก timezone
            for tz_key, tz_info in TZ_MAP.items():
                time_str = format_utc_to_tz(status["spawn_utc"], tz_info["offset_hours"])
                embed.add_field(name=tz_info["label"], value=time_str, inline=True)

            embed.add_field(
                name="⏰ Countdown",
                value=f"<t:{spawn_ts}:R>",
                inline=False,
            )

            # ส่งข้อความ @everyone
            msg = await channel.send(
                content=f"@everyone 🚨 **{boss_data['name']}** เกิดในอีก **{ALERT_BEFORE} นาที!**",
                embed=embed,
            )

            # สร้าง thread อัตโนมัติ
            thread = await msg.create_thread(
                name=f"🐉 {boss_data['name']} spawn — <t:{spawn_ts}:t>",
            )
            await thread.send(f"เตรียมตัว! {boss_data['name']} กำลังจะเกิด <t:{spawn_ts}:R>")

    # ทำความสะอาด alerted_spawns เก่า ๆ (เก่ากว่า 1 ชม.)
    to_remove = set()
    for key in alerted_spawns:
        parts = key.rsplit("_", 1)
        if len(parts) == 2:
            try:
                spawn_dt = datetime.fromisoformat(parts[1])
                if spawn_dt.tzinfo is None:
                    spawn_dt = spawn_dt.replace(tzinfo=timezone.utc)
                if (now_utc - spawn_dt).total_seconds() > 3600:
                    to_remove.add(key)
            except ValueError:
                pass
    alerted_spawns -= to_remove


@boss_alert_loop.before_loop
async def before_alert_loop():
    await bot.wait_until_ready()


# ============================================================
# Slash Commands
# ============================================================

@bot.tree.command(name="bosslist", description="แสดงตารางเวลาเกิดบอส")
async def cmd_bosslist(interaction: discord.Interaction):
    tz_key = get_user_timezone(interaction.user.id)
    kills = get_all_kills()
    tz_offset = get_tz_offset(tz_key)

    image_buf = render_boss_table(BOSSES, kills, tz_offset=tz_offset, tz_label=tz_key)
    file = discord.File(image_buf, filename="boss_table.png")

    tz_label = get_tz_label(tz_key)
    now_local = datetime.now(timezone(timedelta(hours=tz_offset)))

    embed = discord.Embed(
        title="📋 ตารางเวลาเกิดบอส",
        description=f"เรียงตามบอสที่ใกล้เกิดที่สุด · {tz_label} · อัปเดต {now_local.strftime('%H:%M')}",
        color=0x5865F2,
    )
    embed.set_image(url="attachment://boss_table.png")

    view = BossControlViewV2()
    await interaction.response.send_message(embed=embed, file=file, view=view)

    # เก็บ message id
    msg = await interaction.original_response()
    global boss_table_message_id
    boss_table_message_id = msg.id


@bot.tree.command(name="settimezone", description="ตั้ง timezone ของคุณ")
@app_commands.choices(tz=[
    app_commands.Choice(name="🇹🇭 ไทย (UTC+7)", value="TH"),
    app_commands.Choice(name="🇵🇭 ฟิลิปปินส์ (UTC+8)", value="PH"),
    app_commands.Choice(name="🇷🇺 มอสโก (UTC+3)", value="RU"),
])
async def cmd_settimezone(interaction: discord.Interaction, tz: app_commands.Choice[str]):
    set_user_timezone(interaction.user.id, tz.value)
    await interaction.response.send_message(
        f"✅ ตั้ง timezone ของคุณเป็น **{tz.name}** เรียบร้อยแล้ว!",
        ephemeral=True,
    )


@bot.tree.command(name="killed", description="บันทึกเวลาฆ่าบอส")
@app_commands.choices(boss=[
    app_commands.Choice(name=data["name"], value=bid)
    for bid, data in BOSSES.items()
])
async def cmd_killed(interaction: discord.Interaction, boss: app_commands.Choice[str]):
    tz_key = get_user_timezone(interaction.user.id)
    modal = KillTimeModal(boss.value, boss.name, tz_key)
    await interaction.response.send_modal(modal)


@bot.tree.command(name="reloadbosses", description="โหลด bosses.json ใหม่ (Admin)")
@app_commands.default_permissions(administrator=True)
async def cmd_reload(interaction: discord.Interaction):
    reload_bosses()
    await interaction.response.send_message(
        f"✅ โหลด bosses.json ใหม่แล้ว! ({len(BOSSES)} บอส)",
        ephemeral=True,
    )


# ============================================================
# Persistent Views (ให้ปุ่มทำงานหลัง restart)
# ============================================================

@bot.event
async def on_ready():
    print(f"✅ {bot.user} is online!")
    print(f"📋 Loaded {len(BOSSES)} bosses")

    # Register persistent views
    bot.add_view(BossControlViewV2())

    # Sync slash commands
    try:
        synced = await bot.tree.sync()
        print(f"🔄 Synced {len(synced)} commands")
    except Exception as e:
        print(f"❌ Failed to sync: {e}")

    # Start alert loop
    if not boss_alert_loop.is_running():
        boss_alert_loop.start()


# ============================================================
# Run
# ============================================================

if __name__ == "__main__":
    init_db()
    bot.run(CONFIG["bot_token"])
