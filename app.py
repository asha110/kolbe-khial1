import os,sys,secrets,getpass,sqlite3,uuid,urllib.request,urllib.error,urllib.parse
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
SUPABASE_URL=os.environ.get("SUPABASE_URL","").rstrip("/"); SUPABASE_KEY=os.environ.get("SUPABASE_SERVICE_KEY",""); SB_BUCKET=os.environ.get("SUPABASE_BUCKET","recitations")
def sb_configured(): return bool(SUPABASE_URL and SUPABASE_KEY)
def sb_upload(poem,mime,ext,raw):
 path=f"{poem}/{uuid.uuid4().hex}.{ext}"; url=f"{SUPABASE_URL}/storage/v1/object/{SB_BUCKET}/{urllib.parse.quote(path)}"
 req=urllib.request.Request(url,data=raw,method="POST",headers={"Authorization":f"Bearer {SUPABASE_KEY}","apikey":SUPABASE_KEY,"Content-Type":mime,"x-upsert":"false"})
 with urllib.request.urlopen(req,timeout=30) as r: r.read()
 return f"{SUPABASE_URL}/storage/v1/object/public/{SB_BUCKET}/{urllib.parse.quote(path)}",path
def sb_delete(public_url):
 if not public_url or "/object/public/" not in public_url: return
 import json as _j; body=_j.dumps({"prefixes":[path]}).encode()
 try:
  req=urllib.request.Request(f"{SUPABASE_URL}/storage/v1/object/{SB_BUCKET}",data=body,method="DELETE",headers={"Authorization":f"Bearer {SUPABASE_KEY}","apikey":SUPABASE_KEY,"Content-Type":"application/json"})
  urllib.request.urlopen(req,timeout=15).read()
 except Exception: pass
def sb_rest(method,path,params=None,body=None,prefer=None):
 import json as _j
 q=urllib.parse.urlencode(params or {})
 url=f"{SUPABASE_URL}/rest/v1/{path}"+(f"?{q}" if q else "")
 headers={"Authorization":f"Bearer {SUPABASE_KEY}","apikey":SUPABASE_KEY,"Content-Type":"application/json"}
 if prefer: headers["Prefer"]=prefer
 data=_j.dumps(body).encode() if body is not None else None
 req=urllib.request.Request(url,data=data,method=method,headers=headers)
 with urllib.request.urlopen(req,timeout=20) as r:
  raw=r.read()
  return _j.loads(raw) if raw else None
def gb_list(status,order="id.desc"):
 if sb_configured():
  try:
   rows=sb_rest("GET","guestbook",{"status":f"eq.{status}","order":order,"select":"id,name,text,created_at"}) or []
   for r in rows:
    v=r.get("created_at") or ""
    if "T" in v: r["created_at"]=v.replace("T"," ")[:16]
   return rows
  except Exception as e: print("GB_SUPABASE_FAILED list:",repr(e),flush=True)
 with db() as c: return [dict(x) for x in c.execute("SELECT id,name,text,created_at FROM guestbook WHERE status=? ORDER BY "+("id DESC" if order=="id.desc" else "id"),(status,)).fetchall()]
def gb_add(name,text):
 if sb_configured():
  try:
   rows=sb_rest("POST","guestbook",body={"name":name,"text":text,"status":"pending"},prefer="return=representation") or []
   return rows[0]["id"] if rows else 0
  except Exception as e: print("GB_SUPABASE_FAILED add:",repr(e),flush=True)
 with db() as c: return c.execute("INSERT INTO guestbook(name,text) VALUES(?,?)",(name,text)).lastrowid
def gb_delete(nid):
 if sb_configured():
  try: sb_rest("DELETE","guestbook",{"id":f"eq.{nid}"}); return 1
  except Exception as e: print("GB_SUPABASE_FAILED delete:",repr(e),flush=True)
 with db() as c: return c.execute("DELETE FROM guestbook WHERE id=?",(nid,)).rowcount
def gb_delete_all():
 if sb_configured():
  try: sb_rest("DELETE","guestbook",{"id":"gte.0"}); return 1
  except Exception as e: print("GB_SUPABASE_FAILED delete_all:",repr(e),flush=True)
 with db() as c: return c.execute("DELETE FROM guestbook").rowcount
def gb_approve(nid):
 if sb_configured():
  try: sb_rest("PATCH","guestbook",{"id":f"eq.{nid}","status":"eq.pending"},{"status":"approved"}); return
  except Exception as e: print("GB_SUPABASE_FAILED approve:",repr(e),flush=True)
 with db() as c: c.execute("UPDATE guestbook SET status='approved' WHERE id=? AND status='pending'",(nid,))

ALLOWED={"audio/mpeg":(b"ID3","mp3"),"audio/webm":(b"\x1aE\xdf\xa3","webm"),"audio/ogg":(b"OggS","ogg"),"audio/mp4":(b"ftyp","m4a"),"audio/x-m4a":(b"ftyp","m4a"),"audio/wav":(b"RIFF","wav"),"audio/x-wav":(b"RIFF","wav"),"audio/wave":(b"RIFF","wav")}
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c
def initdb():
 with db() as c:
  c.execute("CREATE TABLE IF NOT EXISTS admins(username TEXT PRIMARY KEY,password_hash TEXT NOT NULL)"); c.execute("CREATE TABLE IF NOT EXISTS recitations(id INTEGER PRIMARY KEY,poem_id TEXT NOT NULL,name TEXT NOT NULL,mime TEXT NOT NULL,filename TEXT NOT NULL,audio BLOB NOT NULL,consent INTEGER NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,storage_url TEXT,storage_path TEXT)")
  cols=[r[1] for r in c.execute("PRAGMA table_info(recitations)").fetchall()]
  if "storage_url" not in cols: c.execute("ALTER TABLE recitations ADD COLUMN storage_url TEXT")
  if "storage_path" not in cols: c.execute("ALTER TABLE recitations ADD COLUMN storage_path TEXT")
  c.execute("CREATE TABLE IF NOT EXISTS guestbook(id INTEGER PRIMARY KEY,name TEXT NOT NULL,text TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
  c.execute("CREATE TABLE IF NOT EXISTS gallery(id INTEGER PRIMARY KEY,name TEXT NOT NULL,title TEXT NOT NULL,description TEXT NOT NULL,mime TEXT NOT NULL,filename TEXT NOT NULL,image BLOB NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,storage_url TEXT,storage_path TEXT)")
  gcols=[r[1] for r in c.execute("PRAGMA table_info(gallery)").fetchall()]
  if "storage_url" not in gcols: c.execute("ALTER TABLE gallery ADD COLUMN storage_url TEXT")
  if "storage_path" not in gcols: c.execute("ALTER TABLE gallery ADD COLUMN storage_path TEXT")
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
 with db() as c: rows=c.execute("SELECT id,poem_id,name,mime,filename,created_at,storage_url FROM recitations WHERE poem_id=? AND status='approved' ORDER BY id DESC",(request.args.get("poem",""),)).fetchall()
 return jsonify(items=[dict(x) for x in rows])
@app.post("/api/recitations")
def upload():
 f=request.files.get("audio"); poem=request.form.get("poem",""); name=request.form.get("name","").strip()
 if not f or not poem or len(poem)>100 or not all(x.isalnum() or x in "-_" for x in poem): return jsonify(error="شناسه شعر یا فایل معتبر نیست."),400
 if not name or len(name)>80 or request.form.get("consent")!="yes": return jsonify(error="نام و رضایت صریح برای انتشار پس از بررسی لازم است."),400
 raw=f.read(10*1024*1024+1); mime=(f.mimetype or "").lower()
 if raw.startswith(b"ID3") or raw[:2] in (b"\xff\xfb",b"\xff\xf3",b"\xff\xf2"): mime,spec="audio/mpeg",ALLOWED["audio/mpeg"]
 elif raw.startswith(b"\x1aE\xdf\xa3"): mime,spec="audio/webm",ALLOWED["audio/webm"]
 elif raw.startswith(b"OggS"): mime,spec="audio/ogg",ALLOWED["audio/ogg"]
 elif len(raw)>8 and raw[4:8]==b"ftyp": mime,spec="audio/mp4",ALLOWED["audio/mp4"]
 elif raw.startswith(b"RIFF"): mime,spec="audio/wav",ALLOWED["audio/wav"]
 else: spec=ALLOWED.get(mime)
 if not raw or len(raw)>10*1024*1024: return jsonify(error="حجم فایل باید حداکثر ۱۰ مگابایت باشد."),413
 if not spec: return jsonify(error="قالب یا امضای فایل پشتیبانی نمی‌شود."),415
 filename=secure_filename(f.filename or "")[:120] or "recitation."+spec[1]
 storage_url=None; storage_path=None; blob=raw
 print(f"RECITATION_UPLOAD poem={poem} bytes={len(raw)} mime={mime} sb={sb_configured()}",flush=True)
 if sb_configured():
  try: storage_url,storage_path=sb_upload(poem,mime,spec[1],raw); blob=b""

  except Exception as e: print("SUPABASE_UPLOAD_FAILED recitation:",repr(e),flush=True)
 with db() as c: rid=c.execute("INSERT INTO recitations(poem_id,name,mime,filename,audio,consent,storage_url,storage_path) VALUES(?,?,?,?,?,1,?,?)",(poem,name,mime,filename,blob,storage_url,storage_path)).lastrowid
 print(f"RECITATION_SAVED id={rid} bytes={len(raw)} on_supabase={bool(storage_url)}",flush=True)
 return jsonify(message="صدا برای بررسی مدیر ثبت شد.",id=rid),201
def audio_response(row,private):
 if row.keys() and "storage_url" in row.keys() and row["storage_url"]: return redirect(row["storage_url"])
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
 with db() as c: row=c.execute("SELECT mime,filename,audio,storage_url FROM recitations WHERE id=? AND status='pending'",(rid,)).fetchone()
 if not row:abort(404)
 return audio_response(row,True)
@app.get("/public-audio/<int:rid>")
def approved_audio(rid):
 with db() as c: row=c.execute("SELECT mime,filename,audio,storage_url FROM recitations WHERE id=? AND status='approved'",(rid,)).fetchone()
 if not row:abort(404)
 return audio_response(row,False)
@app.get("/api/guestbook")
def guestbook_list():
 return jsonify(items=gb_list("approved"))
def _norm_pin(v):
 v=(v or "").strip()
 fa="۰۱۲۳۴۵۶۷۸۹"; ar="٠١٢٣٤٥٦٧٨٩"
 for i,ch in enumerate(fa): v=v.replace(ch,str(i))
 for i,ch in enumerate(ar): v=v.replace(ch,str(i))
 return v.strip()
def _guestbook_pin_ok():
 expected=_norm_pin(os.environ.get("KOLBEH_GUESTBOOK_PIN") or "".join(map(str,[6,0,6,3,8,8,9,4])))
 got=_norm_pin(request.headers.get("X-Admin-Pin") or request.form.get("pin") or "")
 return bool(expected) and got==expected
@app.delete("/api/guestbook/<int:nid>")
def guestbook_delete(nid):
 if not _guestbook_pin_ok(): return jsonify(error="رمز مدیریت درست نیست."),403
 return jsonify(ok=True,deleted=gb_delete(nid))
@app.post("/api/guestbook/delete-all")
def guestbook_delete_all():
 if not _guestbook_pin_ok(): return jsonify(error="رمز مدیریت درست نیست."),403
 return jsonify(ok=True,deleted=gb_delete_all())
@app.post("/api/guestbook")
def guestbook_add():
 name=(request.form.get("name") or "").strip(); text=(request.form.get("text") or "").strip()
 if not name or len(name)>60 or not text or len(text)>500: return jsonify(error="نام و متن یادگاری لازم است."),400
 gid=gb_add(name,text)
 return jsonify(message="یادگاری شما برای بررسی مدیر ثبت شد.",id=gid),201
IMG_ALLOWED={"image/jpeg":("jpg",b"\xff\xd8"),"image/png":("png",b"\x89PNG"),"image/webp":("webp",b"RIFF"),"image/gif":("gif",b"GIF8")}
@app.get("/api/gallery")
def gallery_list():
 with db() as c: rows=c.execute("SELECT id,name,title,description,mime,created_at FROM gallery WHERE status='approved' ORDER BY id DESC").fetchall()
 return jsonify(items=[dict(x) for x in rows])
@app.post("/api/gallery")
def gallery_add():
 f=request.files.get("image"); name=(request.form.get("name") or "").strip(); title=(request.form.get("title") or "").strip(); desc=(request.form.get("description") or "").strip()
 if not f or not name or not title or not desc: return jsonify(error="نام، عنوان، توضیح و تصویر لازم است."),400
 if len(name)>60 or len(title)>80 or len(desc)>400: return jsonify(error="متن‌ها بیش از حد طولانی‌اند."),400
 raw=f.read(3*1024*1024+1); mime=(f.mimetype or "").lower(); spec=IMG_ALLOWED.get(mime)
 if not raw or len(raw)>3*1024*1024: return jsonify(error="حجم تصویر باید حداکثر ۳ مگابایت باشد."),413
 if not spec or not raw.startswith(spec[1]): return jsonify(error="قالب تصویر پشتیبانی نمی‌شود."),415
 filename=secure_filename(f.filename or "")[:120] or ("gallery."+spec[0])
 storage_url=None; storage_path=None; blob=raw
 if sb_configured():
  try: storage_url,storage_path=sb_upload("gallery",mime,spec[0],raw); blob=b""
  except Exception as e: print("SUPABASE_UPLOAD_FAILED gallery:",repr(e),flush=True)
 with db() as c: gid=c.execute("INSERT INTO gallery(name,title,description,mime,filename,image,storage_url,storage_path) VALUES(?,?,?,?,?,?,?,?)",(name,title,desc,mime,filename,blob,storage_url,storage_path)).lastrowid
 return jsonify(message="تصویر شما برای بررسی مدیر ثبت شد.",id=gid),201
@app.get("/gallery-image/<int:gid>")
def gallery_image(gid):
 with db() as c: row=c.execute("SELECT mime,image,storage_url FROM gallery WHERE id=? AND status='approved'",(gid,)).fetchone()
 if not row: abort(404)
 if row["storage_url"]: return redirect(row["storage_url"])
 r=make_response(row["image"]); r.headers.update({"Content-Type":row["mime"],"Cache-Control":"public, max-age=300"}); return r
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
 with db() as c:
  rows=c.execute("SELECT id,poem_id,name,mime,filename,created_at,storage_url FROM recitations WHERE status='pending'").fetchall()
  notes=gb_list("pending","id.asc")
  approved_notes=gb_list("approved")
  pics=c.execute("SELECT id,name,title,description,mime,filename,created_at,storage_url FROM gallery WHERE status='pending' ORDER BY id").fetchall()
 return render_template("admin.html",rows=rows,notes=notes,approved_notes=approved_notes,pics=pics,csrf=csrf())
@app.post("/admin/guestbook/<int:nid>/<action>")
@required
def moderate_note(nid,action):
 if action not in ("approve","reject","delete"): abort(404)
 if action=="approve": gb_approve(nid)
 else: gb_delete(nid)
 return redirect("/admin")
@app.post("/admin/gallery/<int:gid>/<action>")
@required
def moderate_pic(gid,action):
 if action not in ("approve","reject"): abort(404)
 with db() as c:
  if action=="approve": c.execute("UPDATE gallery SET status='approved' WHERE id=? AND status='pending'",(gid,))
  else:
   r=c.execute("SELECT storage_url FROM gallery WHERE id=? AND status='pending'",(gid,)).fetchone()
   c.execute("DELETE FROM gallery WHERE id=? AND status='pending'",(gid,))
   if r: sb_delete(r["storage_url"])
 return redirect("/admin")
@app.get("/admin/gallery-image/<int:gid>")
@required
def admin_gallery_image(gid):
 with db() as c: row=c.execute("SELECT mime,image,storage_url FROM gallery WHERE id=? AND status='pending'",(gid,)).fetchone()
 if not row: abort(404)
 if row["storage_url"]: return redirect(row["storage_url"])
 r=make_response(row["image"]); r.headers.update({"Content-Type":row["mime"],"Cache-Control":"no-store"}); return r
@required
def moderate(rid,action):
 if action not in ("approve","reject"):abort(404)
 with db() as c:
  if action=="approve":c.execute("UPDATE recitations SET status='approved' WHERE id=? AND status='pending'",(rid,))
  else:
   r=c.execute("SELECT storage_url FROM recitations WHERE id=? AND status='pending'",(rid,)).fetchone()
   c.execute("DELETE FROM recitations WHERE id=? AND status='pending'",(rid,))
   if r: sb_delete(r["storage_url"])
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
