# کلبه‌ای از جنس خیال — انتشار بدون وابستگی به سیستم شخصی

## معماری پیشنهادی (سیستم تو همیشه روشن نیست)
- سایت استاتیک: Cloudflare Pages / Netlify / Vercel (رایگان، بدون خواب)
- بک‌اند Flask (صدا + پنل مدیریت): Render یا Railway (رایگان/ارزان)
- دیتابیس SQLite فعلی فقط روی همان سرور ابری می‌ماند؛ روی کامپیوتر تو چیزی اجرا نمی‌شود.

## راه سریع: Render
1. این پوشه (بدون .venv و cloudflared) را در GitHub بگذار.
2. در render.com -> New Web Service -> ریپو را وصل کن.
3. Build Command: pip install -r requirements.txt
4. Start Command: gunicorn app:app --bind 0.0.0.0:$PORT
5. Environment variables:
   KOLBEH_SESSION_SECRET = یک رشته تصادفی بلند
   KOLBEH_COOKIE_SECURE = 1
   KOLBEH_DATA_DIR = /tmp/data  (توجه: در پلن رایگان فایل‌ها بعد از ری‌استارت پاک می‌شوند!)
6. بعد از بالا آمدن سرویس، یک بار Shell/Run Command:
   python app.py init-admin

## هشدار مهم نسخه رایگان
Render رایگان بعد از ~50 ثانیه بی‌کاری می‌خوابد و دیتای /tmp پاک می‌شود.
برای دائمی واقعی یکی از این‌ها لازم است:
الف) پلن پولی کوچک Render/Railway، یا
ب) مهاجرت دیتابیس + فایل صوتی به Supabase (Postgres + Storage) — سرور لازم نیست، سیستم تو هم لازم نیست.

## راه حرفه‌ای بدون سرور (پیشنهاد نهایی)
- فرانت: Cloudflare Pages
- صداها و تأیید مدیر: Supabase Storage + جدول recitations با RLS
- پنل مدیر: همان admin.html با لاگین Supabase
در این حالت هیچ سروری همیشه روشن نیست و هزینه = صفر.
