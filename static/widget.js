(() => {
  const script = document.currentScript;
  const root = (script && script.dataset.root) || '';

  async function getCsrf() {
    const r = await fetch(root + '/api/csrf');
    if (!r.ok) throw new Error('csrf ' + r.status);
    return (await r.json()).csrf;
  }
  async function fetchList(poem, list) {
    const r = await fetch(root + '/api/recitations?poem=' + encodeURIComponent(poem));
    if (!r.ok) throw new Error('list ' + r.status);
    const data = await r.json();
    list.innerHTML = '';
    (data.items || []).forEach(x => {
      const label = document.createElement('p');
      label.textContent = x.name;
      const a = document.createElement('audio');
      a.controls = true;
      a.src = root + '/public-audio/' + x.id;
      list.append(label, a);
    });
  }

  document.querySelectorAll('[data-poem-id]').forEach(el => {
    if (el.dataset.voicesReady) return;
    el.dataset.voicesReady = '1';
    const poem = el.dataset.poemId;
    if (!poem) return;

    el.innerHTML = `<section class="kv-widget" dir="rtl"><h3>صدای همراهان</h3><div class="kv-list" aria-live="polite"></div><form class="kv-form"><label>نام شما<input name="name" maxlength="80" required></label><label>فایل صوتی یا ضبط صدا<input name="audio" type="file" accept="audio/*" required></label><button type="button" class="kv-record">شروع ضبط</button><button type="button" class="kv-stop" disabled>پایان ضبط</button><audio class="kv-preview" controls hidden></audio><label class="kv-consent"><input name="consent" type="checkbox" required> رضایت می‌دهم صدایم پس از بررسی مدیر به‌صورت عمومی منتشر شود.</label><button type="submit" class="kv-submit">ارسال برای بررسی</button><p role="status"></p></form></section>`;

    const form = el.querySelector('form');
    const status = el.querySelector('[role=status]');
    const list = el.querySelector('.kv-list');
    const submitBtn = form.querySelector('.kv-submit');
    let csrf = '';

    // Load list in background; form works even if this is slow (Render cold start).
    getCsrf().then(t => { csrf = t; }).catch(() => {});
    fetchList(poem, list).catch(() => { status.textContent = 'اتصال به سرویس صدا برقرار نشد؛ باز هم می‌توانید ارسال را امتحان کنید.'; });

    // Recording (unchanged behaviour, just tidy)
    const record = form.querySelector('.kv-record'), stop = form.querySelector('.kv-stop'), preview = form.querySelector('.kv-preview');
    let recorder, chunks = [], stream;
    record.onclick = async () => {
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) throw new Error('unsupported');
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const type = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4'].find(t => MediaRecorder.isTypeSupported(t)) || '';
        recorder = new MediaRecorder(stream, type ? { mimeType: type } : {});
        chunks = [];
        recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
        recorder.onstop = () => {
          const mt = recorder.mimeType || 'audio/webm';
          const b = new Blob(chunks, { type: mt });
          const ext = mt.includes('ogg') ? 'ogg' : (mt.includes('mp4') ? 'm4a' : 'webm');
          const dt = new DataTransfer();
          dt.items.add(new File([b], 'recitation.' + ext, { type: mt }));
          form.querySelector('[name=audio]').files = dt.files;
          preview.src = URL.createObjectURL(b);
          preview.hidden = false;
          stream.getTracks().forEach(t => t.stop());
        };
        recorder.start(); record.disabled = true; stop.disabled = false;
        setTimeout(() => { if (recorder && recorder.state === 'recording') recorder.stop(); }, 120000);
      } catch (e) {
        status.textContent = 'ضبط صدا در این مرورگر ممکن نیست؛ از انتخاب فایل استفاده کنید. (ضبط به HTTPS یا localhost نیاز دارد.)';
      }
    };
    stop.onclick = () => { if (recorder && recorder.state === 'recording') { recorder.stop(); record.disabled = false; stop.disabled = true; } };

    // Submit handler attached IMMEDIATELY + instant feedback
    form.onsubmit = async e => {
      e.preventDefault();
      const fileInput = form.querySelector('[name=audio]');
      const file = fileInput.files && fileInput.files[0];
      if (!file) { status.textContent = 'ابتدا فایل را انتخاب یا ضبط کنید.'; return; }
      if (!form.querySelector('[name=consent]').checked) { status.textContent = 'گزینه‌ی رضایت را تیک بزنید.'; return; }
      submitBtn.disabled = true;
      status.textContent = 'در حال ارسال… لطفاً صبر کنید (سرور ممکن است تازه بیدار شده باشد).';
      try {
        if (!csrf) csrf = await getCsrf();
        const fd = new FormData();
        fd.append('poem', poem);
        fd.append('name', form.querySelector('[name=name]').value);
        fd.append('consent', 'yes');
        fd.append('audio', file);
        fd.append('csrf', csrf);
        const ctrl = new AbortController();
        const timer = setTimeout(() => ctrl.abort(), 180000);
        let r;
        try { r = await fetch(root + '/api/recitations', { method: 'POST', body: fd, signal: ctrl.signal }); }
        finally { clearTimeout(timer); }
        let j = {};
        try { j = await r.json(); } catch (_) { j = { error: 'پاسخ سرور خوانا نبود. (کد ' + r.status + ')' }; }
        if (r.ok) {
          status.textContent = j.message || 'صدا برای بررسی مدیر ثبت شد. ممنون!';
          form.reset(); preview.hidden = true;
        } else {
          status.textContent = (j.error || 'ارسال انجام نشد.') + ' (کد ' + r.status + ')';
          if (r.status === 400) csrf = ''; // stale token -> refetch next time
        }
      } catch (err) {
        status.textContent = (err && err.name === 'AbortError')
          ? 'سرور پاسخ نداد (۳ دقیقه). یک بار دیگر تلاش کنید؛ اگر باز هم خطا داد، از بخش دفتر مهمان یک متن کوتاه بفرستید تا بفهمیم مشکل از فایل است یا از کل ارسال.'
          : 'ارسال انجام نشد؛ اتصال اینترنت را بررسی کنید.';
      } finally {
        submitBtn.disabled = false;
      }
    };
  });
})();
