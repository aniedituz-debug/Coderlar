import os, logging, asyncio, json, re
from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, MessageHandler, CommandHandler, ContextTypes, filters
import config

# Modules
from modules.members import load_members, get_member_name, add_member
from modules.downloader import handle_instagram, handle_youtube
from modules.antivirus import is_suspicious_file, is_suspicious_link
from modules.repair import log_exception, analyze_errors, get_pending_patches, apply_patch
from modules.code_translate import translate_code
from modules.learning import record_user_activity
from utils.file_manager import ensure_folders

logging.basicConfig(filename=config.LOG_FILE, level=logging.ERROR,
                    format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

ensure_folders([config.DATA_DIR, 'logs', config.INSTAGRAM_FOLDER, config.YOUTUBE_FOLDER])

# --- HELPERS ---
def extract_links(text):
    return re.findall(r"(https?://\S+)", text or "")

# --- COMMANDS ---
async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Salom! Coderlar guruhiga xush kelibsiz.")

async def members_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = load_members()
    msg = f"📌 Guruh: {data.get('group_name','Coderlar')}\n\n"
    for uid,name in data.get("members",{}).items():
        msg += f"- {name} (ID: {uid})\n"
    await update.message.reply_text(msg)

async def add_member_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.message.reply_text("⚠ Siz admin emassiz.")
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("Foydalanish: /addmember <ID> <Name>")
        return
    try:
        uid = int(args[0])
    except:
        await update.message.reply_text("ID raqam bo'lishi kerak.")
        return
    name = " ".join(args[1:])
    add_member(uid, name)
    await update.message.reply_text(f"✅ Qo'shildi: {name} ({uid})")

async def admin_panel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.message.reply_text("⚠ Siz admin emassiz.")
        return
    webapp_url = f"{config.WEBHOOK_URL}/admin?token={context.bot.token}"
    keyboard = [[InlineKeyboardButton("🔧 Admin Panel (Web)", web_app={"url": webapp_url})]]
    markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("Admin panelni ochish:", reply_markup=markup)

# Message handler: antivirus, downloaders, code translate trigger, learning, talk-mode
async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        msg = update.message
        if not msg:
            return
        user = update.effective_user
        record_user_activity(user.id, command=None, interest=None)

        # File/document check
        if msg.document:
            if is_suspicious_file(msg.document.file_name):
                try:
                    await msg.delete()
                except:
                    pass
                await msg.reply_text("⚠️ Xavfli fayl aniqlanib o'chirildi.")
                return

        # Text/link checks
        if msg.text:
            # antivirus link check
            links = extract_links(msg.text)
            for l in links:
                if is_suspicious_link(l):
                    try:
                        await msg.delete()
                    except:
                        pass
                    await msg.reply_text("⚠️ Xavfli link o'chirildi.")
                    return
                # downloader triggers
                if "instagram.com" in l:
                    await msg.reply_text("⏳ Instagramdan yuklanmoqda...")
                    path = await handle_instagram(l)
                    if path:
                        try:
                            await msg.reply_video(open(path,"rb"))
                        except Exception:
                            await msg.reply_text("❌ Yuklab bo'lmadi.")
                    else:
                        await msg.reply_text("❌ Yuklab bo'lmadi.")
                    return
                if "youtu" in l:
                    await msg.reply_text("⏳ YouTube'dan yuklanmoqda...")
                    path = await handle_youtube(l)
                    if path:
                        try:
                            await msg.reply_video(open(path,"rb"))
                        except Exception:
                            await msg.reply_text("❌ Yuklab bo'lmadi.")
                    else:
                        await msg.reply_text("❌ Yuklab bo'lmadi.")
                    return

            # Code translate command inline: /translate py js (then next message is code)
            if msg.text.startswith("/translate"):
                args = msg.text.split()
                if len(args) >=3:
                    src, tgt = args[1], args[2]
                    await msg.reply_text(f"{src} → {tgt}: kodni keyingi xabarda yuboring.")
                    context.user_data["await_translate"] = (src,tgt)
                    return

            # If awaiting code translate
            if context.user_data.get("await_translate") and msg.text and not msg.text.startswith("/"):
                src,tgt = context.user_data.pop("await_translate")
                result = translate_code(msg.text, src, tgt)
                await msg.reply_text(f"✅ Tarjima ({src}→{tgt}):\n```
{result}
```", parse_mode="Markdown")
                return

        # default: respond in talk-mode based on members
        name = get_member_name(user.id)
        fname = (user.first_name or "").lower()
        if "nodir" in fname or name.lower()=="nodirbek":
            await msg.reply_text("Voy, Nodirbekjon keldingmi? 😊")
        elif name.lower().startswith("omad") or name.lower()=="omadbek":
            await msg.reply_text("Assalomu alaykum, Domla Omadbek! Hurmat bilan.")
        elif name.lower().startswith("jasur") or name.lower()=="jasurbek":
            await msg.reply_text("Ha, Jasur, nima gap?")
        elif name.lower().startswith("zarifa") or name.lower()=="zarifaxon":
            await msg.reply_text("Assalomu alaykum, Zarifaxon. Yordam kerakmi?")
        else:
            await msg.reply_text("Xo'jayin, topshiriq bormi?")

    except Exception as e:
        logger.exception("Handler error")
        log_exception(e)
        # notify admins
        for aid in config.ADMIN_IDS:
            try:
                await context.bot.send_message(aid, f"⚠️ Xatolik: {e}")
            except:
                pass

# Webhook receiver
async def handle_webhook(request):
    data = await request.json()
    await application.update_queue.put(Update.de_json(data, application.bot))
    return web.Response(text="OK")

# small healthcheck
async def index(request):
    return web.Response(text="OK")

# --- Startup / Shutdown ---
async def on_startup(app_):
    if config.WEBHOOK_URL:
        await application.bot.set_webhook(f"{config.WEBHOOK_URL}/webhook")
        print("Webhook set.")
    else:
        print("WEBHOOK_URL not set; please set env var for webhook usage.")

async def on_shutdown(app_):
    await application.stop()
    await application.shutdown()
    try:
        if config.WEBHOOK_URL:
            await application.bot.delete_webhook()
    except:
        pass

# --- Build application ---
application = Application.builder().token(config.BOT_TOKEN).build()
application.add_handler(CommandHandler("start", start_cmd))
application.add_handler(CommandHandler("members", members_cmd))
application.add_handler(CommandHandler("addmember", add_member_cmd))
application.add_handler(CommandHandler("admin", admin_panel_cmd))
application.add_handler(MessageHandler(filters.ALL & (~filters.COMMAND), on_message))

# aiohttp app for webhook + admin webapp static
webapp = web.Application()
webapp.router.add_post("/webhook", handle_webhook)
webapp.router.add_get("/", index)
# serve admin static HTML and simple API endpoints (see modules/admin_webapp)
from modules.admin_webapp import setup_admin_routes
setup_admin_routes(webapp, application)

webapp.on_startup.append(on_startup)
webapp.on_cleanup.append(on_shutdown)

if __name__ == "__main__":
    web.run_app(webapp, port=int(os.getenv("PORT", 8080)))
