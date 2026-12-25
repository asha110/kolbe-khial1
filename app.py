import os,sys,secrets,getpass,sqlite3
from functools import wraps
from flask import Flask,request,session,redirect,url_for,render_template,jsonify,abort,make_response,send_file
from werkzeug.security import generate_password_hash,check_password_hash
from werkzeug.utils import secure_filename
ROOT=os.path.dirname(os.path.abspath(__file__)); DATA=os.environ.get("KOLBEH_DATA_DIR",os.path.join(ROOT,"data")); os.makedirs(DATA,exist_ok=True); DB=os.path.join(DATA,"kolbeh.sqlite3")
app=Flask(__name__)
key=os.environ.get("KOLBEH_SESSION_SECRET"); keyfile=os.path.join(DATA,".session-secret")
if not key:
 if not os.path.exists(keyfile):
  try:
   fd=os.open(keyfile,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600); os.write(fd,secrets.token_hex(48).encode()); os.close(fd)
  except FileExistsError: pass
 key=open(keyfile).read().strip()
app.secret_key=key; app.config.update(MAX_CONTENT_LENGTH=11*1024*1024,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",SESSION_COOKIE_SECURE=os.environ.get("KOLBEH_COOKIE_SECURE")=="1")
ALLOWED={"audio/mpeg":(b"ID3","mp3"),"audio/webm":(b"\x1aE\xdf\xa3","webm"),"audio/ogg":(b"OggS","ogg"),"audio/mp4":(b"ftyp","m4a"),"audio/x-m4a":(b"ftyp","m4a"),"audio/wav":(b"RIFF","wav"),"audio/x-wav":(b"RIFF","wav"),"audio/wave":(b"RIFF","wav")}
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def initdb():
 with db() as c:
  c.execute("CREATE TABLE IF NOT EXISTS admins(username TEXT PRIMARY KEY,password_hash TEXT NOT NULL)"); c.execute("CREATE TABLE IF NOT EXISTS recitations(id INTEGER PRIMARY KEY,poem_id TEXT NOT NULL,name TEXT NOT NULL,mime TEXT NOT NULL,filename TEXT NOT NULL,audio BLOB NOT NULL,consent INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
def csrf():
 if "csrf" not in session: session["csrf"]=secrets.token_urlsafe(32)
 return session["csrf"]
@app.before_request
def guard():
 if request.method in ("POST","PUT","DELETE"):
  t=request.form.get("csrf") or request.headers.get("X-CSRF-Token")
  if not t or not secrets.compare_digest(t,session.get("csrf","")): abort(400,"CSRF validation failed")
@app.after_request
def headers(r):
 r.headers["X-Content-Type-Options"]="nosniff"; r.headers["Referrer-Policy"]="same-origin"; r.headers["X-Frame-Options"]="SAMEORIGIN"; return r
def required(f):
 @wraps(f)
 def w(*a,**k):
  if not session.get("admin"): return redirect(url_for("login"))
  return f(*a,**k)
 return w
@app.get("/")
def home():
 f=os.path.join(ROOT,"site","index.html"); return send_file(f) if os.path.isfile(f) else render_template("demo.html")
@app.get("/demo")
def demo(): return render_template("demo.html")
@app.get("/<path:name>")
def legacy(name):
 folder=os.path.realpath(os.path.join(ROOT,"site")); target=os.path.realpath(os.path.join(folder,name))
 if target.startswith(folder+os.sep) and os.path.isfile(target): return send_file(target)
 abort(404)
@app.get("/api/csrf")
def csrf_endpoint(): return jsonify(csrf=csrf())
@app.get("/api/recitations")
def listing():
 with db() as c: rows=c.execute("SELECT id,poem_id,name,mime,filename,created_at FROM recitations WHERE poem_id=? AND status='approved' ORDER BY id DESC",(request.args.get("poem",""),)).fetchall()
 return jsonify(items=[dict(x) for x in rows])
@app.post("/api/recitations")
def upload():
 f=request.files.get("audio"); poem=request.form.get("poem",""); name=request.form.get("name","").strip()
 if not f or not poem or len(poem)>100 or not all(x.isalnum() or x in "-_" for x in poem): return jsonify(error="شناسه شعر یا فایل معتبر نیست."),400
 if not name or len(name)>80 or request.form.get("consent")!="yes": return jsonify(error="نام و رضایت صریح برای انتشار پس از بررسی لازم است."),400
 raw=f.read(10*1024*1024+1); mime=(f.mimetype or "").lower(); spec=ALLOWED.get(mime)
 if not raw or len(raw)>10*1024*1024: return jsonify(error="حجم فایل باید حداکثر ۱۰ مگابایت باشد."),413
 if not spec or spec[0] in ("mp3","webm","ogg","wav") and not raw.startswith(spec[0] and spec[0].encode() if False else spec[1]) or spec[0]=="m4a" and b"ftyp" not in raw[:64]: return jsonify(error="قالب یا امضای فایل پشتیبانی نمی‌شود."),415
 filename=secure_filename(f.filename or "")[:120] or "recitation."+spec[1]
 with db() as c: rid=c.execute("INSERT INTO recitations(poem_id,name,mime,filename,audio,consent) VALUES(?,?,?,?,?,1)",(poem,name,mime,filename,raw)).lastrowid
 return jsonify(message="صدا برای بررسی مدیر ثبت شد.",id=rid),201
def audio_response(row,private):
 data=row["audio"]; start=0; end=len(data)-1; status=200
 if request.headers.get("Range"):
  try:
   a,b=request.headers["Range"].removeprefix("bytes=").split("-",1); start=int(a or 0); end=int(b or end)
   if start>end or end>=len(data): raise ValueError
   status=206
  except Exception: abort(416)
 r=make_response(data[start:end+1],status); r.headers.update({"Content-Type":row["mime"],"Accept-Ranges":"bytes","Content-Length":str(end-start+1),"Content-Disposition":"inline","Cache-Control":"no-store, private" if private else "public, max-age=300"})
 if status==206:r.headers["Content-Range"]=f"bytes {start}-{end}/{len(data)}"
 return r
@app.get("/audio/<int:rid>")
def pending_audio(rid):
 if not session.get("admin"): abort(404)
 with db() as c: row=c.execute("SELECT mime,filename,audio FROM recitations WHERE id=? AND status='pending'",(rid,)).fetchone()
 if not row:abort(404)
 return audio_response(row,True)
@app.get("/public-audio/<int:rid>")
def approved_audio(rid):
 with db() as c: row=c.execute("SELECT mime,filename,audio FROM recitations WHERE id=? AND status='approved'",(rid,)).fetchone()
 if not row:abort(404)
 return audio_response(row,False)
@app.get("/admin/login")
def login(): return render_template("login.html",csrf=csrf())
@app.post("/admin/login")
def login_post():
 with db() as c: row=c.execute("SELECT password_hash FROM admins WHERE username='admin'").fetchone()
 if row and check_password_hash(row[0],request.form.get("password","")):
  session.clear();session["admin"]=True;session["csrf"]=secrets.token_urlsafe(32);return redirect("/admin")
 return render_template("login.html",csrf=csrf(),error="گذرواژه نادرست است."),401
@app.post("/admin/logout")
@required
def logout():session.clear();return redirect("/admin/login")
@app.get("/admin")
@required
def admin():
 with db() as c: rows=c.execute("SELECT id,poem_id,name,mime,filename,created_at FROM recitations WHERE status='pending'").fetchall()
 return render_template("admin.html",rows=rows,csrf=csrf())
@app.post("/admin/<int:rid>/<action>")
@required
def moderate(rid,action):
 if action not in ("approve","reject"):abort(404)
 with db() as c:
  if action=="approve":c.execute("UPDATE recitations SET status='approved' WHERE id=? AND status='pending'",(rid,))
  else:c.execute("DELETE FROM recitations WHERE id=? AND status='pending'",(rid,))
 return redirect("/admin")
def init_admin():
 initdb()
 with db() as c:
  if c.execute("SELECT 1 FROM admins WHERE username='admin'").fetchone():print("مدیر از پیش تنظیم شده است.");return
  a=getpass.getpass("گذرواژه مدیر جدید: ");b=getpass.getpass("تکرار گذرواژه: ")
  if a!=b or len(a)<12:raise SystemExit("گذرواژه‌ها باید برابر و حداقل ۱۲ نویسه باشند.")
  c.execute("INSERT INTO admins VALUES(?,?)",("admin",generate_password_hash(a)));print("حساب مدیر آماده شد.")
initdb()
_pw=os.environ.get("KOLBEH_ADMIN_PASSWORD")
if _pw and len(_pw)>=12:
 with db() as c:
  if not c.execute("SELECT 1 FROM admins WHERE username='admin'").fetchone(): c.execute("INSERT INTO admins VALUES(?,?)",("admin",generate_password_hash(_pw)))
if __name__=="__main__":
 if len(sys.argv)>1 and sys.argv[1]=="init-admin":init_admin()
 else:initdb();app.run(host="127.0.0.1",port=5000,debug=False)
