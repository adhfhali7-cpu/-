import os
import logging
import requests
import asyncio
import re
import random
import httpx
import urllib.parse
import uuid
from fpdf import FPDF
import docx
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

# ============================================================
# 1) الإعدادات والمفاتيح (تقرأ من Render مباشرة)
# ============================================================
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")

ADSUN_TOKEN = os.environ.get("ADSUN_TOKEN")
ADSUN_BLOCK_ID = os.environ.get("ADSUN_BLOCK_ID", "50317")

RENDER_EXTERNAL_URL = os.environ.get("RENDER_EXTERNAL_URL")
PORT = int(os.environ.get("PORT", 8080))

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
user_states = {}

# ============================================================
# 2) دالة إرسال الإعلان (Adsun)
# ============================================================
async def show_adsun_ad(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int, language: str = "ar"):
    if not ADSUN_TOKEN: return
    
    params = {"tgid": user_id, "blockid": ADSUN_BLOCK_ID, "language": language, "token": ADSUN_TOKEN}
    try:
        async with httpx.AsyncClient() as client:
            r = await client.get("https://api.adsun.io/advbot", params=params, timeout=5.0)
            if r.status_code != 200: return 
            ad = r.json()
            keyboard = []
            if ad.get("button_name") and ad.get("click_url"):
                keyboard.append([InlineKeyboardButton(text=ad["button_name"], url=ad["click_url"])])
            if ad.get("button_reward_name") and ad.get("reward_url"):
                keyboard.append([InlineKeyboardButton(text=ad["button_reward_name"], url=ad["reward_url"])])
            reply_markup = InlineKeyboardMarkup(keyboard) if keyboard else None
            
            if ad.get("image_url"):
                await context.bot.send_photo(chat_id=chat_id, photo=ad["image_url"], caption=ad.get("text_html", "إعلان"), parse_mode="HTML", reply_markup=reply_markup, protect_content=True)
            else:
                await context.bot.send_message(chat_id=chat_id, text=ad.get("text_html", "إعلان"), parse_mode="HTML", reply_markup=reply_markup, protect_content=True)
    except Exception as e:
        logging.error(f"Ads Error: {e}")

# ============================================================
# 3) دوال توليد الصور وإنشاء الملفات
# ============================================================
def generate_image_url(prompt):
    encoded_prompt = urllib.parse.quote(prompt)
    return f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1024&height=1024&nologo=true"

def create_pdf(text_content, filepath):
    pdf = FPDF()
    pdf.add_page()
    try:
        # يفضل رفع خط arial.ttf إلى GitHub لدعم العربية في الـ PDF
        pdf.add_font("Arial", "", "arial.ttf", uni=True)
        pdf.set_font("Arial", size=14)
    except:
        pdf.set_font("Helvetica", size=14)
        
    clean_text = re.sub(r'[*#_~>\-]', '', text_content)
    for line in clean_text.split('\n'):
        try:
            pdf.multi_cell(0, 10, line)
        except:
            pass
    pdf.output(filepath)

def create_word(text_content, filepath):
    doc = docx.Document()
    clean_text = re.sub(r'[*#_~>\-]', '', text_content)
    doc.add_paragraph(clean_text)
    doc.save(filepath)

# ============================================================
# 4) دالة الذكاء الاصطناعي
# ============================================================
def get_ai_response(system_prompt, user_text):
    hidden_instructions = (
        "\n\nتعليمات النظام (لا تظهر للمستخدم): "
        "إذا طلب المستخدم صورة، يجب أن ترد بالضبط بهذا الشكل: [IMAGE: وصف دقيق للصورة بالإنجليزية] "
        "إذا طلب المستخدم ملف PDF، يجب أن ترد بالضبط بهذا الشكل: [PDF: المحتوى الكامل] "
        "إذا طلب المستخدم ملف وورد أو Word، يجب أن ترد بالضبط بهذا الشكل: [WORD: المحتوى الكامل] "
        "استخدم هذه الأقواس فقط إذا كان المستخدم يطلب شيئاً منها."
    )
    
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    data = {
        "model": "openai/gpt-oss-120b", 
        "messages": [
            {"role": "system", "content": system_prompt + hidden_instructions}, 
            {"role": "user", "content": user_text}
        ], 
        "max_tokens": 1500
    }
    try:
        response = requests.post("https://api.groq.com/openai/v1/chat/completions", headers=headers, json=data, timeout=60)
        response.raise_for_status()
        return response.json()['choices'][0]['message']['content']
    except Exception as e:
        return f"⚠️ حدث خطأ في الاتصال بالذكاء الاصطناعي."

# ============================================================
# 5) الأزرار الرئيسية
# ============================================================
def get_main_keyboard():
    keyboard = [
        [InlineKeyboardButton("1️⃣ المصمم الذكي", callback_data='smart_designer')],
        [InlineKeyboardButton("2️⃣ خبير الأقمشة", callback_data='fabric_expert')],
        [InlineKeyboardButton("3️⃣ الباترون والمقاسات", callback_data='pattern_measurements')],
        [InlineKeyboardButton("4️⃣ التطريز والزخرفة", callback_data='embroidery')],
        [InlineKeyboardButton("5️⃣ التصميم ثلاثي الأبعاد", callback_data='3d_design')],
        [InlineKeyboardButton("6️⃣ إدارة الإنتاج", callback_data='production_mgmt')],
        [InlineKeyboardButton("7️⃣ المساعد التعليمي", callback_data='educational_assistant')]
    ]
    return InlineKeyboardMarkup(keyboard)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_states[update.effective_user.id] = None
    welcome_text = (
        "👗 **مرحباً بك في مساعد مصمم الأزياء والخياط** 👗\n\n"
        "أنا بوت ذكي يمكنني:\n"
        "✅ الإجابة على أسئلتك النصية.\n"
        "🖼️ رسم وتوليد صور التصاميم لك.\n"
        "📄 إنشاء ملفات PDF أو Word وإرسالها لك.\n\n"
        "اختر أحد الأقسام أدناه للبدء:"
    )
    await update.message.reply_text(welcome_text, reply_markup=get_main_keyboard(), parse_mode='Markdown')

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action = query.data
    user_states[query.from_user.id] = action

    prompts = {
        'smart_designer': "لقد اخترت المصمم الذكي. أخبرني عن نوع الفستان، المناسبة، أو اطلب مني 'رسم صورة' لتصميمك.",
        'fabric_expert': "لقد اخترت خبير الأقمشة. ما هو التصميم الذي تعمل عليه؟ أو اطلب مني 'ملف PDF' بخصائص الأقمشة.",
        'pattern_measurements': "لقد اخترت الباترون والمقاسات. أرسل لي قياسات الجسم وسأحسبها لك، أو اطلب 'ملف وورد' بذلك.",
        'embroidery': "لقد اخترت التطريز والزخرفة. أخبرني بالتفاصيل أو اطلب صورة لنمط تطريز.",
        '3d_design': "لقد اخترت التصميم ثلاثي الأبعاد. صف لي التصميم أو اطلب مني رسمه بالذكاء الاصطناعي.",
        'production_mgmt': "لقد اخترت إدارة الإنتاج. أخبرني بالأرقام، أو اطلب 'ملف PDF' بتقرير التكاليف.",
        'educational_assistant': "لقد اخترت المساعد التعليمي. اسألني ما تشاء أو اطلب 'ملف Word' بشرح الدرس."
    }
    
    try:
        await query.edit_message_text(text=prompts[action], parse_mode='Markdown')
    except Exception as e:
        pass

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    user_text = update.message.text
    section = user_states.get(user_id, 'smart_designer')
    
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    
    system_prompts = {
        'smart_designer': "أنت مصمم أزياء عالمي محترف. قدم أفكاراً مبتكرة بتفصيل دقيق.",
        'fabric_expert': "أنت خبير أقمشة. حدد أنواع الأقمشة واقترح بدائل.",
        'pattern_measurements': "أنت خبير باترون وخياطة. احسب المقاسات بدقة واشرح الخطوات.",
        'embroidery': "أنت خبير تطريز وزخرفة. اقترح نقوشاً وأنواع غرز.",
        '3d_design': "أنت مصمم أزياء رقمي. صف التصميم من جميع الزوايا.",
        'production_mgmt': "أنت مدير إنتاج. احسب التكاليف ونظم المراحل.",
        'educational_assistant': "أنت أستاذ في أكاديمية تصميم أزياء. اشرح الأساسيات بأسلوب مبسط."
    }
    
    current_system_prompt = system_prompts.get(section, "أنت مساعد ذكي في تصميم الأزياء.")
    
    ai_reply = await asyncio.to_thread(get_ai_response, current_system_prompt, user_text)
    
    # ============================================================
    # تنفيذ الأوامر
    # ============================================================
    
    if "[IMAGE:" in ai_reply.upper():
        match = re.search(r'\[IMAGE:\s*(.*?)\]', ai_reply, re.IGNORECASE | re.DOTALL)
        if match:
            image_prompt = match.group(1).strip()
            status_msg = await update.message.reply_text("🎨 جاري رسم وتوليد الصورة... يرجى الانتظار.")
            image_url = generate_image_url(image_prompt)
            try:
                await context.bot.send_photo(
                    chat_id=update.effective_chat.id,
                    photo=image_url,
                    caption=f"✨ **تم توليد الصورة بنجاح**\n\n{user_text}",
                    reply_markup=get_main_keyboard()
                )
                await status_msg.delete()
            except Exception as e:
                await status_msg.edit_text("❌ حدث خطأ أثناء توليد الصورة.")
            return

    elif "[PDF:" in ai_reply.upper():
        match = re.search(r'\[PDF:\s*(.*?)\]', ai_reply, re.IGNORECASE | re.DOTALL)
        if match:
            pdf_content = match.group(1).strip()
            status_msg = await update.message.reply_text("📄 جاري إنشاء ملف PDF...")
            
            filename = f"design_{uuid.uuid4().hex[:6]}.pdf"
            try:
                await asyncio.to_thread(create_pdf, pdf_content, filename)
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=open(filename, "rb"),
                    filename="تصميم_الأزياء.pdf",
                    caption="✅ **إليك ملف PDF الخاص بك.**",
                    reply_markup=get_main_keyboard()
                )
                await status_msg.delete()
                os.remove(filename)
            except Exception as e:
                await status_msg.edit_text("❌ حدث خطأ في إنشاء الملف.")
            return

    elif "[WORD:" in ai_reply.upper():
        match = re.search(r'\[WORD:\s*(.*?)\]', ai_reply, re.IGNORECASE | re.DOTALL)
        if match:
            word_content = match.group(1).strip()
            status_msg = await update.message.reply_text("📝 جاري إنشاء ملف Word...")
            
            filename = f"design_{uuid.uuid4().hex[:6]}.docx"
            try:
                await asyncio.to_thread(create_word, word_content, filename)
                await context.bot.send_document(
                    chat_id=update.effective_chat.id,
                    document=open(filename, "rb"),
                    filename="تصميم_الأزياء.docx",
                    caption="✅ **إليك ملف Word الخاص بك.**",
                    reply_markup=get_main_keyboard()
                )
                await status_msg.delete()
                os.remove(filename)
            except Exception as e:
                await status_msg.edit_text("❌ حدث خطأ في إنشاء الملف.")
            return

    else:
        if random.randint(1, 3) == 1:
            await show_adsun_ad(context, update.effective_chat.id, user_id, "ar")
            
        cleaned_reply = re.sub(r'[*#_~>\-]', '', ai_reply).strip()
        if len(cleaned_reply) > 4000:
            for i in range(0, len(cleaned_reply), 4000):
                await update.message.reply_text(cleaned_reply[i:i+4000])
        else:
            await update.message.reply_text(cleaned_reply, reply_markup=get_main_keyboard())

# ============================================================
# 6) التشغيل
# ============================================================
if __name__ == '__main__':
    print("👗 جاري تشغيل بوت التصميم...")
    
    custom_request = HTTPXRequest(connect_timeout=60.0, read_timeout=60.0, write_timeout=60.0)
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).request(custom_request).concurrent_updates(True).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    if RENDER_EXTERNAL_URL:
        print(f"✅ يعمل بنظام Webhook على: {RENDER_EXTERNAL_URL}")
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{RENDER_EXTERNAL_URL}/{TELEGRAM_TOKEN}"
        )
    else:
        print("✅ يعمل بنظام Polling (محلي)")
        app.run_polling()