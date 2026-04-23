# 🐉 Boss Timer Bot

Discord bot สำหรับติดตามเวลาเกิดบอสในเกม — บันทึกเวลาฆ่า, แจ้งเตือน 5 นาทีก่อนเกิด, สร้างเธรดอัตโนมัติ

## 📦 โครงสร้างไฟล์

```
boss-bot/
├── bot.py              # Main bot
├── canvas.py           # Pillow วาดตารางเป็น PNG
├── database.py         # SQLite helper
├── config.json         # ตั้งค่า bot
├── bosses.json         # รายการบอส (แก้ไขได้)
├── requirements.txt    # Dependencies
├── fonts/              # ฟอนต์ภาษาไทย (ต้องเพิ่มเอง)
│   └── NotoSansThai-Regular.ttf
│   └── NotoSansThai-Bold.ttf
├── images/             # รูปบอส
│   ├── kundun.png
│   ├── selupan.png
│   ├── medusa.png
│   └── nightmare.png
└── data.db             # (auto-generated) ฐานข้อมูล
```

## 🚀 วิธีติดตั้ง

### 1. ติดตั้ง Dependencies

```bash
pip install -r requirements.txt
```

### 2. ติดตั้งฟอนต์ภาษาไทย

ดาวน์โหลด Noto Sans Thai จาก Google Fonts แล้ววางในโฟลเดอร์ `fonts/`:

```bash
mkdir -p fonts
# ดาวน์โหลดจาก https://fonts.google.com/noto/specimen/Noto+Sans+Thai
# วางไฟล์ NotoSansThai-Regular.ttf และ NotoSansThai-Bold.ttf ในโฟลเดอร์ fonts/
```

หรือติดตั้งใน system:
```bash
sudo apt install fonts-noto-core fonts-noto-extra  # Ubuntu/Debian
```

### 3. เตรียมรูปบอส

วางรูปบอสในโฟลเดอร์ `images/` ตาม path ที่กำหนดใน `bosses.json`:

```bash
mkdir -p images
# วางรูป kundun.png, selupan.png, medusa.png, nightmare.png
```

ขนาดแนะนำ: **100×110 px** หรือใหญ่กว่า (bot จะ resize ให้)

### 4. ตั้งค่า config.json

```json
{
  "bot_token": "ใส่ token ของ bot",
  "boss_timer_channel_id": 1234567890,    // ID ช่องแสดงตาราง
  "boss_alert_channel_id": 1234567890,    // ID ช่องแจ้งเตือน
  ...
}
```

### 5. สร้าง Discord Bot

1. ไปที่ https://discord.com/developers/applications
2. New Application → Bot → Copy Token
3. เปิด Privileged Gateway Intents: Message Content Intent
4. OAuth2 → URL Generator → เลือก `bot` + `applications.commands`
5. Bot Permissions: Send Messages, Create Public Threads, Embed Links, Attach Files, Mention Everyone, Use Slash Commands
6. Invite bot ด้วย URL ที่ generate ได้

### 6. รัน

```bash
python bot.py
```

## 📋 คำสั่ง

| คำสั่ง | ใช้งาน |
|---|---|
| `/bosslist` | แสดงตารางบอส + ปุ่มจัดการ |
| `/killed <บอส>` | บันทึกเวลาฆ่าบอส (เปิด modal) |
| `/settimezone <tz>` | ตั้ง timezone ของตัวเอง (TH/PH/RU) |
| `/reloadbosses` | โหลด bosses.json ใหม่ (Admin only) |

## 🎛️ ปุ่มใต้ตาราง

1. **Dropdown** — เลือกบอสที่ต้องการจัดการ
2. **⚔️ บันทึกเวลาตาย** — เปิด popup กรอกเวลา
3. **🔄 รีเซ็ต** — ล้างข้อมูลเวลาตายของบอส
4. **🧵 สร้างเธรด** — สร้างเธรดในห้อง alerts

## 🔔 แจ้งเตือนอัตโนมัติ

- Bot เช็คทุก 30 วินาที
- แจ้งเตือน **5 นาทีก่อนบอสเกิด** (ปรับได้ใน config)
- @everyone + embed แสดงเวลาทุก timezone
- สร้างเธรดอัตโนมัติ

## ➕ เพิ่มบอสใหม่

แก้ไข `bosses.json`:

```json
{
  "boss_key": {
    "name": "ชื่อบอส",
    "respawn_minutes": 360,
    "image": "images/boss.png"
  }
}
```

แล้วใช้ `/reloadbosses` ใน Discord (ต้องเป็น Admin)

## 🌐 Timezone

- ทุกเวลาเก็บเป็น **UTC** ในฐานข้อมูล
- ผู้เล่นตั้ง timezone ของตัวเองด้วย `/settimezone`
- ตอนกรอกเวลา modal จะบอกว่ากรอกตาม timezone ไหน
- ตารางแสดงเวลาตาม timezone ของผู้ดู
- แจ้งเตือนแสดงเวลาทุก timezone พร้อมกัน
