from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import httpx
import os

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── KONFIGURASI ─────────────────────────────────────────────────────────────
RAPIDAPI_KEY     = os.environ.get("RAPIDAPI_KEY", "")
TELEGRAM_TOKEN   = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# Simpan status agar notif "TARGET TERCAPAI" tidak terkirim berulang
notified_targets: set = set()


# ─── AMBIL FOLLOWER DARI RAPIDAPI ────────────────────────────────────────────

async def get_tiktok_followers(username: str) -> dict:
    username = username.lstrip("@")

    url = "https://tiktok-api23.p.rapidapi.com/api/user/info"
    headers = {
        "x-rapidapi-key": RAPIDAPI_KEY,
        "x-rapidapi-host": "tiktok-api23.p.rapidapi.com"
    }
    params = {"uniqueId": username}

    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.get(url, headers=headers, params=params)
            data = resp.json()

            user_info    = data.get("userInfo", {})
            stats        = user_info.get("stats", {})
            user         = user_info.get("user", {})
            followers    = stats.get("followerCount", 0)
            display_name = user.get("nickname", username)

            if followers == 0:
                raise HTTPException(status_code=404, detail=f"Data tidak ditemukan untuk @{username}")

            return {
                "success": True,
                "username": username,
                "display_name": display_name,
                "followers": followers,
                "followers_formatted": format_number(followers),
                "profile_url": f"https://www.tiktok.com/@{username}",
            }

        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error: {str(e)}")


def format_number(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.2f}M"
    elif n >= 1_000:
        return f"{n/1_000:.1f}K"
    return str(n)

def progress_bar(pct: float) -> str:
    """Buat visual progress bar dari emoji."""
    filled = int(pct / 10)
    empty  = 10 - filled
    return "🟩" * filled + "⬜" * empty

# ─── KIRIM TELEGRAM ──────────────────────────────────────────────────────────

async def send_telegram(message: str) -> bool:
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
    }
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            resp = await client.post(url, json=payload)
            return resp.status_code == 200
        except Exception:
            return False


# ─── ENDPOINTS ───────────────────────────────────────────────────────────────

@app.get("/")
def root():
    return {"message": "TikTok Follower Monitor API aktif ✓"}


@app.get("/followers/{username}")
async def get_followers(username: str):
    return await get_tiktok_followers(username)


@app.get("/check/{username}/{target}")
async def check_target(username: str, target: int):
    """
    Dipanggil dashboard setiap 15 menit.
    - Kirim update progress ke Telegram setiap kali dipanggil
    - Kirim notif spesial SEKALI saat target tercapai
    """
    data = await get_tiktok_followers(username)

    followers    = data["followers"]
    remaining    = max(0, target - followers)
    progress_pct = round(min(100, (followers / target) * 100), 2)
    reached      = followers >= target

    data["target"]       = target
    data["reached"]      = reached
    data["remaining"]    = remaining
    data["progress_pct"] = progress_pct

    notif_key = f"{username}_{target}"

    if reached and notif_key not in notified_targets:
        # ── Notif SPESIAL: target tercapai (dikirim sekali) ──────────────────
        notified_targets.add(notif_key)
        msg = (
            f"🎉 <b>TARGET TERCAPAI!</b>\n\n"
            f"👤 <b>@{data['username']}</b> ({data['display_name']})\n"
            f"👥 Followers: <b>{followers:,}</b> ({data['followers_formatted']})\n"
            f"🎯 Target: <b>{target:,}</b>\n\n"
            f"{progress_bar(100)} 100%\n\n"
            f"🔗 {data['profile_url']}"
        )
        data["telegram_sent"] = await send_telegram(msg)

    else:
        # ── Notif RUTIN: update setiap 15 menit ──────────────────────────────
        bar = progress_bar(progress_pct)
        msg = (
            f"📊 <b>Update Follower</b>\n\n"
            f"👤 <b>@{data['username']}</b> ({data['display_name']})\n"
            f"👥 Followers: <b>{followers:,}</b> ({data['followers_formatted']})\n"
            f"🎯 Target: {target:,}\n"
            f"📉 Sisa: <b>{remaining:,}</b> lagi\n\n"
            f"{bar} {progress_pct}%\n\n"
            f"{'✅ Sudah tercapai!' if reached else '⏳ Masih monitoring...'}"
        )
        data["telegram_sent"] = await send_telegram(msg)

    return data


@app.post("/test-telegram")
async def test_telegram():
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        raise HTTPException(status_code=400, detail="Token atau Chat ID belum diset di Railway.")

    sent = await send_telegram(
        "✅ <b>TikTok Monitor aktif!</b>\n\n"
        "Bot Telegram lo berhasil terhubung ke server Railway.\n"
        "Lo akan dapat update follower setiap 15 menit."
    )
    if sent:
        return {"success": True, "message": "Pesan test berhasil dikirim!"}
    raise HTTPException(status_code=500, detail="Gagal. Cek token dan chat ID.")
