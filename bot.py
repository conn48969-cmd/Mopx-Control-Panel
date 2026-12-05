import os
import asyncio
import base64
import shutil
import zipfile
import platform
import subprocess
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime
from urllib.parse import quote

import requests
from dotenv import load_dotenv
import user_manager as users
import status_sync
import backup_db
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
GH_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
DEFAULT_REPO = os.getenv("GITHUB_REPO", "Mopx-Uploads").strip()
WORK = Path(os.getenv(
    "WORKSPACE", "~/Mopx-Control-Bot/workspace"
)).expanduser().resolve()

WORK.mkdir(parents=True, exist_ok=True)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("MopxBot")


def allowed(update):
    return bool(
        update.effective_user
        and OWNER_ID > 0
        and (
            update.effective_user.id == OWNER_ID
            or users.approved(update.effective_user.id)
        )
    )


async def guard(update):
    if not allowed(update):
        uid = update.effective_user.id if update.effective_user else "unknown"
        await update.effective_message.reply_text(
            f"⛔ غير مصرح لك.\nTelegram ID: {uid}\nاستخدم /register لطلب التسجيل."
        )
        return False

    uid = update.effective_user.id
    if uid != OWNER_ID:
        msg = update.effective_message.text or "استخدام البوت"
        users.log_activity(uid, msg[:100])
    return True


def safe_path(name):
    p = (WORK / name).resolve()
    if p != WORK and WORK not in p.parents:
        raise ValueError("المسار خارج مساحة العمل ممنوع.")
    return p


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update):
        return

    keyboard = [
        [InlineKeyboardButton("📱 حالة الهاتف", callback_data="status"),
         InlineKeyboardButton("📂 الملفات", callback_data="files")],
        [InlineKeyboardButton("🐙 GitHub", callback_data="github"),
         InlineKeyboardButton("🧰 Termux", callback_data="tools")],
        [InlineKeyboardButton("🆘 المساعدة", callback_data="help")]
    ]

    await update.message.reply_text(
        "🚀 أهلاً بك في Mopx Control Bot\n"
        "مركز التحكم في Termux وملفاتك وGitHub.",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def help_cmd(update, context):
    if not await guard(update):
        return

    await update.message.reply_text(
        "📚 قائمة الأوامر:\n\n"
        "/start - القائمة الرئيسية\n"
        "/status - حالة الهاتف\n"
        "/storage - مساحة التخزين\n"
        "/files - عرض الملفات\n"
        "/files اسم_المجلد - عرض مجلد\n"
        "/mkdir الاسم - إنشاء مجلد\n"
        "/get اسم_الملف - إرسال ملف\n"
        "/backup - نسخة احتياطية\n"
        "/tools - أوامر Termux المتاحة\n"
        "/run uptime - مدة تشغيل الجهاز\n"
        "/run disk - مساحة التخزين\n"
        "/run memory - معلومات الذاكرة\n"
        "/github - فحص اتصال GitHub\n"
        "/repos - عرض المستودعات\n"
        "/repo_create الاسم - إنشاء مستودع خاص\n\n"
        "أرسل ملفاً للبوت ليحفظه داخل workspace."
    )


async def status_cmd(update, context):
    if not await guard(update):
        return

    total, used, free = shutil.disk_usage(str(WORK))
    text = (
        "📱 حالة الهاتف وTermux\n\n"
        f"النظام: {platform.system()}\n"
        f"المعمارية: {platform.machine()}\n"
        f"Python: {platform.python_version()}\n"
        f"المساحة الكلية: {total // 1024**3} GB\n"
        f"المساحة المستخدمة: {used // 1024**3} GB\n"
        f"المساحة المتاحة: {free // 1024**3} GB"
    )
    await update.message.reply_text(text)


async def storage_cmd(update, context):
    if not await guard(update):
        return
    await update.message.reply_text(run_fixed("disk"))


async def files_cmd(update, context):
    if not await guard(update):
        return

    try:
        folder = safe_path(" ".join(context.args) if context.args else ".")
        if not folder.is_dir():
            await update.message.reply_text("المجلد غير موجود.")
            return

        entries = sorted(folder.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
        lines = []
        for p in entries[:70]:
            mark = "📁" if p.is_dir() else "📄"
            lines.append(f"{mark} {p.name}")

        await update.message.reply_text(
            "📂 الملفات:\n\n" + ("\n".join(lines) or "المجلد فارغ")
        )
    except Exception as e:
        await update.message.reply_text(f"خطأ: {e}")


async def mkdir_cmd(update, context):
    if not await guard(update):
        return
    if not context.args:
        await update.message.reply_text("استخدم: /mkdir اسم_المجلد")
        return

    try:
        p = safe_path(" ".join(context.args))
        p.mkdir(parents=True, exist_ok=True)
        await update.message.reply_text(f"✅ تم إنشاء: {p.name}")
    except Exception as e:
        await update.message.reply_text(f"خطأ: {e}")


async def get_cmd(update, context):
    if not await guard(update):
        return
    if not context.args:
        await update.message.reply_text("استخدم: /get اسم_الملف")
        return

    try:
        p = safe_path(" ".join(context.args))
        if not p.is_file():
            await update.message.reply_text("الملف غير موجود.")
            return
        if p.stat().st_size > 45 * 1024 * 1024:
            await update.message.reply_text("الملف أكبر من حد الإرسال.")
            return

        with p.open("rb") as f:
            await update.message.reply_document(document=f, filename=p.name)
    except Exception as e:
        await update.message.reply_text(f"خطأ: {e}")



def github_upload_file(path):
    if not GH_TOKEN:
        raise ValueError("رمز GitHub غير مضبوط.")

    user = github_request("GET", "/user")
    owner = user["login"]

    try:
        repo = github_request("GET", f"/repos/{owner}/{DEFAULT_REPO}")
    except ValueError as e:
        if "GitHub API 404" not in str(e):
            raise
        repo = github_request(
            "POST", "/user/repos",
            json={
                "name": DEFAULT_REPO,
                "private": True,
                "auto_init": True,
                "description": "Private uploads by Mopx Control Bot"
            }
        )

    name = path.relative_to(WORK).as_posix()
    endpoint = (
        f"/repos/{owner}/{DEFAULT_REPO}/contents/"
        f"{quote(name, safe='/')}"
    )

    sha = None
    try:
        current = github_request("GET", endpoint)
        sha = current.get("sha")
    except ValueError as e:
        if "GitHub API 404" not in str(e):
            raise

    content = base64.b64encode(path.read_bytes()).decode("ascii")
    payload = {
        "message": f"Upload {name} via Mopx Bot",
        "content": content
    }
    if sha:
        payload["sha"] = sha

    result = github_request("PUT", endpoint, json=payload)
    return result["content"]["html_url"]


async def receive_file(update, context):
    if not await guard(update):
        return

    doc = update.message.document
    if not doc:
        return

    name = Path(doc.file_name or "telegram_file").name
    try:
        p = safe_path(name)
        if doc.file_size and doc.file_size > 20 * 1024 * 1024:
            await update.message.reply_text("الملف أكبر من الحد المسموح.")
            return

        telegram_file = await context.bot.get_file(doc.file_id)
        await telegram_file.download_to_drive(custom_path=p)

        try:
            url = github_upload_file(p)
            await update.message.reply_text(
                f"✅ تم حفظ الملف ورفعه إلى GitHub!\n"
                f"📁 الملف: {name}\n"
                f"🐙 المستودع: {DEFAULT_REPO}\n{url}"
            )
        except Exception as e:
            await update.message.reply_text(
                f"✅ تم حفظ الملف محلياً: {name}\n"
                f"❌ فشل رفعه إلى GitHub: {e}"
            )
    except Exception as e:
        await update.message.reply_text(f"فشل حفظ الملف: {e}")


async def backup_cmd(update, context):
    if not await guard(update):
        return

    archive = WORK.parent / (
        "Mopx_Backup_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".zip"
    )

    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for p in WORK.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(WORK))

        with archive.open("rb") as f:
            await update.message.reply_document(
                document=f, filename=archive.name,
                caption="✅ النسخة الاحتياطية"
            )
    except Exception as e:
        await update.message.reply_text(f"فشل النسخ: {e}")
    finally:
        archive.unlink(missing_ok=True)


def run_fixed(name):
    commands = {
        "uptime": ["uptime"],
        "disk": ["df", "-h"],
        "memory": ["free", "-h"]
    }

    if name not in commands:
        return "⛔ الأمر غير مسموح. المتاح: uptime, disk, memory"

    try:
        result = subprocess.run(
            commands[name],
            capture_output=True,
            text=True,
            timeout=10
        )
        return (result.stdout or result.stderr or "لا توجد نتيجة")[:3500]
    except FileNotFoundError:
        return "الأمر غير متوفر في Termux."
    except Exception as e:
        return f"خطأ: {e}"


async def logs_cmd(update, context):
    if not await guard(update):
        return

    log_file = Path("mopx.log")
    if not log_file.exists():
        await update.message.reply_text("لا يوجد سجل أحداث حتى الآن.")
        return

    content = log_file.read_text(encoding="utf-8", errors="replace")
    content = content[-3500:] or "السجل فارغ."
    await update.message.reply_text(
        "📋 آخر أحداث البوت:\n" + content
    )


async def health_cmd(update, context):
    if not await guard(update):
        return

    checks = []
    checks.append("🟢 البوت: يعمل")

    db_path = Path.home() / ".mopx_control_users.db"
    checks.append(
        "🟢 قاعدة البيانات: موجودة" if db_path.exists()
        else "🔴 قاعدة البيانات: غير موجودة"
    )

    log_path = Path("mopx.log")
    checks.append(
        "🟢 سجل الأحداث: موجود" if log_path.exists()
        else "🟡 سجل الأحداث: لم يُنشأ بعد"
    )

    checks.append(
        "🟢 GitHub Token: مضبوط" if os.getenv("GITHUB_TOKEN")
        else "🔴 GitHub Token: غير مضبوط"
    )

    await update.message.reply_text(
        "🩺 فحص صحة Mopx Control\\n\\n" + "\\n".join(checks)
    )


async def tools_cmd(update, context):
    if not await guard(update):
        return
    await update.message.reply_text(
        "🧰 أوامر Termux المسموحة:\n"
        "/run uptime\n/run disk\n/run memory\n\n"
        "لا يتم تشغيل أوامر Shell عشوائية."
    )


async def run_cmd(update, context):
    if not await guard(update):
        return
    if len(context.args) != 1:
        await update.message.reply_text(
            "استخدم: /run uptime أو /run disk أو /run memory"
        )
        return
    await update.message.reply_text(run_fixed(context.args[0]))


def github_request(method, endpoint, **kwargs):
    if not GH_TOKEN:
        raise ValueError("GitHub غير مربوط. أضف GITHUB_TOKEN في .env")

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GH_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28"
    }

    response = requests.request(
        method, "https://api.github.com" + endpoint,
        headers=headers, timeout=20, **kwargs
    )

    if not response.ok:
        raise ValueError(
            f"GitHub API {response.status_code}: {response.text[:500]}"
        )
    return response.json() if response.content else {}


async def github_cmd(update, context):
    if not await guard(update):
        return
    try:
        user = github_request("GET", "/user")
        await update.message.reply_text(
            f"🐙 GitHub متصل بنجاح!\nالحساب: {user['login']}"
        )
    except Exception as e:
        await update.message.reply_text(str(e))


async def repos_cmd(update, context):
    if not await guard(update):
        return
    try:
        repos = github_request(
            "GET", "/user/repos",
            params={"sort": "updated", "per_page": 20}
        )
        if not repos:
            await update.message.reply_text("لا توجد مستودعات.")
            return

        lines = [
            f"{'🔒' if r['private'] else '🌐'} {r['full_name']}"
            for r in repos[:15]
        ]
        await update.message.reply_text("🐙 مستودعاتك:\n\n" + "\n".join(lines))
    except Exception as e:
        await update.message.reply_text(str(e))


async def repo_create_cmd(update, context):
    if not await guard(update):
        return
    if not context.args:
        await update.message.reply_text("استخدم: /repo_create اسم_المستودع")
        return

    name = " ".join(context.args).strip()
    try:
        repo = github_request(
            "POST", "/user/repos",
            json={
                "name": name,
                "private": True,
                "auto_init": True,
                "description": "Created with Mopx Control Bot"
            }
        )
        await update.message.reply_text(
            "✅ تم إنشاء المستودع الخاص:\n" + repo["html_url"]
        )
    except Exception as e:
        await update.message.reply_text(str(e))



async def register_cmd(update, context):
    user = update.effective_user
    if user.id == OWNER_ID:
        await update.message.reply_text("أنت مالك البوت ولا تحتاج للتسجيل.")
        return

    status = users.register(
        user.id, user.username or "", user.first_name or ""
    )

    if status == "approved":
        await update.message.reply_text("✅ حسابك مسجل وموافق عليه.")
    elif status == "pending":
        await update.message.reply_text("⏳ طلبك قيد انتظار موافقة المالك.")
        try:
            await context.bot.send_message(
                OWNER_ID,
                f"👤 طلب تسجيل جديد\n"
                f"الاسم: {user.first_name}\n"
                f"Username: @{user.username or 'غير متوفر'}\n"
                f"Telegram ID: {user.id}\n\n"
                f"للموافقة أرسل:\n/approve {user.id}"
            )
        except Exception:
            pass
    else:
        await update.message.reply_text("⛔ حسابك غير متاح. تواصل مع المالك.")


async def approve_cmd(update, context):
    if update.effective_user.id != OWNER_ID:
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("الاستخدام: /approve Telegram_ID")
        return

    result = users.approve(int(context.args[0]))
    messages = {
        "ok": "✅ تمت الموافقة على المستخدم.",
        "already": "المستخدم موافق عليه مسبقاً.",
        "full": "⛔ اكتمل الحد الأقصى: 5 مستخدمين.",
        "not_found": "لم أجد طلب هذا المستخدم."
    }
    await update.message.reply_text(messages.get(result, result))


async def users_cmd(update, context):
    if update.effective_user.id != OWNER_ID:
        return

    rows = users.get_users()
    if not rows:
        await update.message.reply_text("لا يوجد مستخدمون مسجلون.")
        return

    labels = {
        "approved": "موافق عليه",
        "pending": "بانتظار الموافقة",
        "blocked": "محظور"
    }
    lines = [
        f"👤 {name or username or 'بدون اسم'} | ID: {uid} | "
        f"{labels.get(status, status)}"
        for uid, username, name, status in rows
    ]
    await update.message.reply_text("👥 المستخدمون:\n\n" + "\n".join(lines))


async def remove_user_cmd(update, context):
    if update.effective_user.id != OWNER_ID:
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("الاستخدام: /remove Telegram_ID")
        return

    uid = int(context.args[0])
    if uid == OWNER_ID:
        await update.message.reply_text("لا يمكن حظر المالك.")
        return

    users.remove(uid)
    await update.message.reply_text(f"⛔ تم حظر المستخدم {uid}.")


async def activity_cmd(update, context):
    if update.effective_user.id != OWNER_ID:
        return

    rows = users.get_activity()
    if not rows:
        await update.message.reply_text("لا يوجد نشاط مسجل حتى الآن.")
        return

    lines = [
        f"ID: {uid} | {action} | {created[:19]}"
        for uid, action, created in rows
    ]
    await update.message.reply_text("📋 سجل النشاط:\n\n" + "\n".join(lines))


async def buttons(update, context):
    query = update.callback_query
    await query.answer()

    if not (
        query.from_user.id == OWNER_ID
        or users.approved(query.from_user.id)
    ):
        await query.edit_message_text("⛔ غير مصرح لك.")
        return

    if query.from_user.id != OWNER_ID:
        users.log_activity(query.from_user.id, "استخدام أزرار البوت")

    if query.data == "status":
        total, used, free = shutil.disk_usage(str(WORK))
        await query.edit_message_text(
            f"📱 Python {platform.python_version()}\n"
            f"المتاح: {free // 1024**3} GB"
        )
    elif query.data == "files":
        names = [p.name for p in WORK.iterdir()]
        await query.edit_message_text(
            "📂 الملفات:\n" + ("\n".join(names[:50]) or "المجلد فارغ")
        )
    elif query.data == "github":
        await query.edit_message_text(
            "GitHub مربوط." if GH_TOKEN else "GitHub غير مربوط. راجع .env"
        )
    elif query.data == "tools":
        await query.edit_message_text(
            "المتاح: /run uptime ، /run disk ، /run memory"
        )
    elif query.data == "help":
        await query.edit_message_text("اكتب /help لعرض جميع الأوامر.")



async def status_sync_loop(app):
    delay = 60

    while True:
        try:
            result = await asyncio.to_thread(status_sync.sync_status)
            print(f"✅ GitHub status synced: {result}")
            delay = 60

        except asyncio.CancelledError:
            raise

        except Exception:
            logging.exception("❌ GitHub status sync failed")
            delay = min(delay * 2, 300)

        await asyncio.sleep(delay)


async def start_status_sync(app):
    app.bot_data["status_sync_task"] = asyncio.create_task(
        status_sync_loop(app)
    )


def main():
    users.init_db()
    backup_path = backup_db.backup()
    print(f'✅ Database backup: {backup_path}')

    # نقل المستخدم المسموح له سابقاً إلى قاعدة البيانات
    legacy_id = 8512012707
    legacy_status = users.register(legacy_id, "", "Existing user")
    if legacy_status == "pending":
        users.approve(legacy_id)

    if not TOKEN or OWNER_ID <= 0:
        raise SystemExit(
            "❌ أكمل BOT_TOKEN و OWNER_ID في ملف .env أولاً."
        )

    app = Application.builder().token(TOKEN).post_init(start_status_sync).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("health", health_cmd))
    app.add_handler(CommandHandler("logs", logs_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("storage", storage_cmd))
    app.add_handler(CommandHandler("files", files_cmd))
    app.add_handler(CommandHandler("mkdir", mkdir_cmd))
    app.add_handler(CommandHandler("get", get_cmd))
    app.add_handler(CommandHandler("backup", backup_cmd))
    app.add_handler(CommandHandler("tools", tools_cmd))
    app.add_handler(CommandHandler("run", run_cmd))
    app.add_handler(CommandHandler("github", github_cmd))
    app.add_handler(CommandHandler("repos", repos_cmd))
    app.add_handler(CommandHandler("repo_create", repo_create_cmd))
    app.add_handler(CommandHandler("register", register_cmd))
    app.add_handler(CommandHandler("approve", approve_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("remove", remove_user_cmd))
    app.add_handler(CommandHandler("activity", activity_cmd))

    from telegram.ext import CallbackQueryHandler
    app.add_handler(CallbackQueryHandler(buttons))
    app.add_handler(MessageHandler(filters.Document.ALL, receive_file))

    print("Mopx Control Bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
