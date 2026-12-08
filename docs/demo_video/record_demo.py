"""Record the TrustFlow AI demo video in a headless browser (only the app page is captured).

Usage (app must be running at http://127.0.0.1:5000):
    python docs/demo_video/record_demo.py

Output: docs/demo_video/TrustFlow_AI_Demo.mp4

How it works:
- Chrome runs headless at 1536x864 CSS px (x1.25 scale = 1920x1080 video). Nothing on the desktop is recorded.
- Time is virtual: every captured frame is 1/FPS seconds of video, so slow server calls are cut out.
- A drawn cursor moves on curved, eased paths (with small overshoots), clicks ripple, and typing is
  per-character with human-like rhythm.
- Narration is generated per beat with the Windows voice and laid onto the timeline at each beat's start.
"""

from __future__ import annotations

import base64
import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

sys.path.insert(0, str(Path(__file__).resolve().parent))
from script import BEATS  # noqa: E402

BASE = "http://127.0.0.1:5000"
OUT_DIR = Path(__file__).resolve().parent
FPS = 25
VW, VH, DSF = 1536, 864, 1.25
VOICE = "Microsoft Zira Desktop"
RNG = random.Random(7)
BEAT = {b["key"]: b for b in BEATS}

OVERLAY_JS = r"""
if (!window.__tf) {
  const css = `
  #tf-cursor{position:fixed;left:0;top:0;width:28px;height:28px;z-index:2147483647;pointer-events:none;
    transform-origin:4px 3px;filter:drop-shadow(0 2px 3px rgba(0,0,0,.35));}
  #tf-ripple{position:fixed;z-index:2147483646;pointer-events:none;border-radius:50%;
    border:2px solid rgba(37,99,235,.95);background:rgba(37,99,235,.16);opacity:0;}
  #tf-caption{position:fixed;bottom:24px;left:50%;z-index:2147483645;pointer-events:none;
    background:rgba(15,23,42,.92);color:#fff;font:500 19px/1.42 Inter,"Segoe UI",sans-serif;
    padding:12px 22px;border-radius:14px;max-width:860px;text-align:center;
    box-shadow:0 10px 30px rgba(0,0,0,.25);opacity:0;transform:translateX(-50%);}
  .tf-hl{position:fixed;z-index:2147483640;pointer-events:none;border:3px solid #4f46e5;border-radius:12px;
    box-shadow:0 0 0 6px rgba(79,70,229,.16),0 8px 30px rgba(79,70,229,.25);opacity:0;}
  .tf-hl span{position:absolute;left:-3px;background:#4f46e5;color:#fff;font:600 14px/1 Inter,"Segoe UI",sans-serif;
    padding:8px 12px;border-radius:8px;white-space:nowrap;}
  #tf-toast{position:fixed;top:78px;left:50%;transform:translateX(-50%);z-index:2147483644;pointer-events:none;
    background:#0b1220;color:#e2e8f0;border:1px solid #334155;border-radius:14px;padding:14px 20px;
    font:500 16px/1.45 Inter,"Segoe UI",sans-serif;box-shadow:0 18px 40px rgba(0,0,0,.35);opacity:0;
    display:flex;gap:12px;align-items:center;max-width:900px;}
  #tf-toast b{color:#fff} #tf-toast .tf-spin{width:18px;height:18px;border:3px solid rgba(147,197,253,.35);
    border-top-color:#93c5fd;border-radius:50%;flex-shrink:0}
  #tf-toast .tf-ok{width:22px;height:22px;border-radius:50%;background:#059669;display:grid;place-items:center;flex-shrink:0}
  #tf-shade{position:fixed;inset:0;z-index:2147483600;background:rgba(11,18,32,.55);backdrop-filter:blur(3px);opacity:0;pointer-events:none}
  #tf-phone{position:fixed;z-index:2147483610;left:50%;top:50%;width:390px;height:760px;margin:-380px 0 0 -195px;
    background:#111;border-radius:46px;padding:12px;box-shadow:0 30px 80px rgba(0,0,0,.5);opacity:0;pointer-events:none}
  #tf-phone .scr{width:100%;height:100%;border-radius:36px;overflow:hidden;display:flex;flex-direction:column;
    background:#efeae2;font-family:Inter,"Noto Sans Tamil","Segoe UI",sans-serif}
  #tf-phone .hd{background:#075e54;color:#fff;padding:38px 14px 12px;display:flex;gap:10px;align-items:center}
  #tf-phone .av{width:38px;height:38px;border-radius:50%;background:#25d366;display:grid;place-items:center;font-weight:700}
  #tf-phone .nm{font-weight:600;font-size:15px} #tf-phone .sb{font-size:11.5px;opacity:.85}
  #tf-phone .bd{flex:1;padding:12px 10px;display:flex;flex-direction:column;justify-content:flex-end;gap:8px;overflow:hidden}
  #tf-phone .day{align-self:center;background:#e1f2fb;color:#54656f;font-size:11px;padding:4px 10px;border-radius:8px}
  #tf-phone .m{max-width:82%;padding:7px 9px 5px;border-radius:9px;font-size:12.5px;line-height:1.38;color:#111b21;
    box-shadow:0 1px .5px rgba(0,0,0,.13);opacity:0}
  #tf-phone .o{align-self:flex-end;background:#d9fdd3} #tf-phone .i{align-self:flex-start;background:#fff}
  #tf-phone .who{font-size:11px;font-weight:700;color:#1f7aec;margin-bottom:2px}
  #tf-phone .tm{font-size:10px;color:#667781;text-align:right;margin-top:2px}
  #tf-phone .doc{display:flex;gap:8px;align-items:center;background:rgba(0,0,0,.05);border-radius:6px;padding:7px;margin-bottom:4px}
  #tf-phone .pdf{width:28px;height:34px;background:#e53935;color:#fff;font-size:9px;font-weight:700;display:grid;place-items:center;border-radius:3px}
  #tf-phone img{width:100%;max-height:78px;object-fit:cover;border-radius:6px;display:block;margin-bottom:4px}
  #tf-phone .vn{display:flex;gap:8px;align-items:center;min-width:220px}
  #tf-phone .pl{width:30px;height:30px;border-radius:50%;background:#00a884;display:grid;place-items:center}
  #tf-phone .wv{flex:1;height:22px;background:repeating-linear-gradient(90deg,#8696a0 0 2px,transparent 2px 5px);
    -webkit-mask:linear-gradient(#000,#000);opacity:.8;border-radius:2px}
  #tf-phone .ft{background:#f0f2f5;padding:10px 12px;display:flex;gap:8px;align-items:center}
  #tf-phone .ip{flex:1;background:#fff;border-radius:20px;padding:9px 14px;color:#8696a0;font-size:13px}
  #tf-tag{position:fixed;z-index:2147483611;left:50%;top:50%;margin:-380px 0 0 230px;width:320px;color:#e2e8f0;
    font:500 15px/1.5 Inter,"Segoe UI",sans-serif;opacity:0;pointer-events:none}
  #tf-tag h3{margin:0 0 8px;color:#fff;font-size:24px;letter-spacing:-.01em}
  #tf-outro{position:fixed;inset:0;z-index:2147483630;opacity:0;pointer-events:none;color:#e2e8f0;
    background:radial-gradient(900px 520px at 12% 0%,rgba(79,70,229,.55),transparent 60%),
    radial-gradient(800px 520px at 100% 100%,rgba(37,99,235,.45),transparent 60%),#0b1220;
    display:flex;flex-direction:column;justify-content:center;padding:0 110px;font-family:Inter,"Segoe UI",sans-serif}
  #tf-outro h1{font-size:64px;margin:0 0 14px;color:#fff;letter-spacing:-.03em}
  #tf-outro p{font-size:24px;margin:0 0 34px;color:#cbd5e1;max-width:900px}
  #tf-outro .chips{display:flex;flex-wrap:wrap;gap:10px;max-width:1100px;margin-bottom:34px}
  #tf-outro .chip{border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.06);padding:8px 14px;border-radius:10px;font-size:15px}
  #tf-outro .chip b{color:#93c5fd;font-weight:600;margin-right:6px}
  #tf-outro .meta{font-size:16px;color:#94a3b8}
  #tf-outro .meta code{background:rgba(255,255,255,.1);padding:2px 8px;border-radius:6px;color:#fff}
  `;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  const add = (id, html) => { const d = document.createElement('div'); d.id = id; if (html) d.innerHTML = html; document.body.appendChild(d); return d; };
  add('tf-cursor', `<svg width="28" height="28" viewBox="0 0 28 28"><path d="M4 3 L4 23 L9.5 17.6 L13.2 26 L16.8 24.4 L13.2 16.3 L21 16.3 Z"
     fill="#0f172a" stroke="#fff" stroke-width="1.8" stroke-linejoin="round"/></svg>`);
  add('tf-ripple'); add('tf-caption'); add('tf-toast'); add('tf-shade'); add('tf-outro'); add('tf-tag');
  add('tf-phone', '<div class="scr"></div>');
  const hls = {};
  window.__tf = {
    cursor(x, y, s) { const c = document.getElementById('tf-cursor'); c.style.transform = `translate(${x - 4}px, ${y - 3}px) scale(${s || 1})`; },
    cursorOpacity(o) { document.getElementById('tf-cursor').style.opacity = o; },
    ripple(x, y, r, o) { const e = document.getElementById('tf-ripple');
      Object.assign(e.style, {left: (x - r) + 'px', top: (y - r) + 'px', width: 2 * r + 'px', height: 2 * r + 'px', opacity: o}); },
    caption(text, o) { const e = document.getElementById('tf-caption'); if (text !== null) e.textContent = text;
      const p = document.getElementById('ai-panel'); let cx = window.innerWidth / 2;
      if (p && p.classList.contains('open')) { const r = p.getBoundingClientRect(); cx = Math.max(470, (r.left - 20) / 2); e.style.maxWidth = Math.min(860, r.left - 60) + 'px'; }
      else { e.style.maxWidth = '860px'; }
      e.style.left = cx + 'px'; e.style.opacity = o; },
    hl(id, el, label, o, color) { let h = hls[id];
      if (!h) { h = document.createElement('div'); h.className = 'tf-hl'; h.innerHTML = '<span></span>'; document.body.appendChild(h); hls[id] = h; }
      if (el) { const r = el.getBoundingClientRect(), pad = 6;
        Object.assign(h.style, {left: (r.left - pad) + 'px', top: (r.top - pad) + 'px', width: (r.width + 2 * pad) + 'px', height: (r.height + 2 * pad) + 'px'});
        const sp = h.querySelector('span'); sp.textContent = label || ''; sp.style.display = label ? 'block' : 'none';
        if (r.top < 60) { sp.style.top = 'auto'; sp.style.bottom = '-36px'; } else { sp.style.top = '-36px'; sp.style.bottom = 'auto'; }
        const c = color || '#4f46e5'; h.style.borderColor = c; sp.style.background = c; }
      h.style.opacity = o; },
    hlOff() { Object.values(hls).forEach(h => h.style.opacity = 0); },
    toast(html, o) { const t = document.getElementById('tf-toast'); if (html !== null) t.innerHTML = html; t.style.opacity = o; },
    spin(a) { const s = document.querySelector('#tf-toast .tf-spin'); if (s) s.style.transform = `rotate(${a}deg)`; },
    phone(html) { document.querySelector('#tf-phone .scr').innerHTML = html; },
    phoneShow(o, dy) { const p = document.getElementById('tf-phone'); p.style.opacity = o; p.style.transform = `translateY(${dy}px)`;
      document.getElementById('tf-shade').style.opacity = o; document.getElementById('tf-tag').style.opacity = o; },
    tag(html) { document.getElementById('tf-tag').innerHTML = html; },
    msg(i, o) { const m = document.querySelectorAll('#tf-phone .m')[i]; if (m) { m.style.opacity = o; m.style.transform = `translateY(${(1 - o) * 10}px) scale(${0.97 + 0.03 * o})`; } },
    outro(html, o) { const e = document.getElementById('tf-outro'); if (html !== null) e.innerHTML = html; e.style.opacity = o; },
  };
}
return true;
"""


def ease(t: float) -> float:
    """Minimum-jerk easing, the velocity profile of real human reaching movements."""
    return t * t * t * (10 - 15 * t + 6 * t * t)


class Recorder:
    def __init__(self, driver, video_path: Path):
        self.d = driver
        self.n = 0
        self.last: bytes | None = None
        self.cx, self.cy = VW * 0.55, VH * 0.6
        self.cursor_scale = 1.0
        self.ff = subprocess.Popen(
            [shutil.which("ffmpeg"), "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
             "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
             "-pix_fmt", "yuv420p", "-r", str(FPS), str(video_path)],
            stdin=subprocess.PIPE,
        )

    # ---------- low level ----------
    def js(self, code, *args):
        if "__tf" in code and "window.__tf)" not in code:
            self.ensure_overlay()
        return self.d.execute_script(code, *args)

    def ensure_overlay(self):
        if not self.d.execute_script("return !!window.__tf"):
            self.d.execute_script(OVERLAY_JS)
            self.d.execute_script("window.__tf.cursor(arguments[0], arguments[1], 1)", self.cx, self.cy)

    def snap(self, n: int = 1):
        self.ensure_overlay()
        data = self.d.execute_cdp_cmd("Page.captureScreenshot", {"format": "jpeg", "quality": 90})["data"]
        self.last = base64.b64decode(data)
        for _ in range(n):
            self.ff.stdin.write(self.last)
        self.n += n

    def hold(self, secs: float):
        k = max(0, round(secs * FPS))
        if k:
            self.snap(k)

    def frames(self, secs: float):
        return max(1, round(secs * FPS))

    # ---------- elements ----------
    def el(self, css=None, xpath=None, timeout=30):
        by, sel = (By.XPATH, xpath) if xpath else (By.CSS_SELECTOR, css)
        try:
            return WebDriverWait(self.d, timeout).until(lambda d: next((e for e in d.find_elements(by, sel) if e.is_displayed()), False))
        except TimeoutException:
            raise RuntimeError(f"Element not found: {sel}")

    def rect(self, e):
        return self.js("const r=arguments[0].getBoundingClientRect();return [r.left,r.top,r.width,r.height];", e)

    # ---------- human-like cursor ----------
    def move(self, target, dur=None, settle=True):
        if not isinstance(target, tuple):
            x, y, w, h = self.rect(target)
            tx = x + w * RNG.uniform(0.38, 0.62) if w < 260 else x + min(w * 0.5, RNG.uniform(60, 140))
            ty = y + h * RNG.uniform(0.4, 0.6)
        else:
            tx, ty = target
        sx, sy = self.cx, self.cy
        dist = math.hypot(tx - sx, ty - sy)
        if dist < 2:
            return
        T = dur or min(1.15, max(0.42, 0.32 + 0.13 * math.log2(1 + dist / 28)))
        # Curved path: one control point pushed sideways, like a wrist arc
        nx, ny = -(ty - sy) / dist, (tx - sx) / dist
        bend = RNG.uniform(0.08, 0.2) * dist * RNG.choice((-1, 1))
        overshoot = dist > 280 and RNG.random() < 0.45
        ox, oy = (tx + (tx - sx) / dist * RNG.uniform(7, 14), ty + (ty - sy) / dist * RNG.uniform(5, 10)) if overshoot else (tx, ty)
        c1x, c1y = sx + (ox - sx) * 0.3 + nx * bend, sy + (oy - sy) * 0.3 + ny * bend
        c2x, c2y = sx + (ox - sx) * 0.75 + nx * bend * 0.35, sy + (oy - sy) * 0.75 + ny * bend * 0.35
        steps = self.frames(T)
        for i in range(1, steps + 1):
            t = ease(i / steps)
            u = 1 - t
            px = u ** 3 * sx + 3 * u * u * t * c1x + 3 * u * t * t * c2x + t ** 3 * ox
            py = u ** 3 * sy + 3 * u * u * t * c1y + 3 * u * t * t * c2y + t ** 3 * oy
            self.js("window.__tf.cursor(arguments[0], arguments[1], 1)", px, py)
            self.snap()
        self.cx, self.cy = ox, oy
        if overshoot:  # small correction back onto the target
            k = self.frames(0.16)
            for i in range(1, k + 1):
                t = ease(i / k)
                self.js("window.__tf.cursor(arguments[0], arguments[1], 1)", ox + (tx - ox) * t, oy + (ty - oy) * t)
                self.snap()
            self.cx, self.cy = tx, ty
        if settle and not isinstance(target, tuple):
            try:
                ActionChains(self.d).move_to_element(target).perform()  # real :hover state
            except Exception:
                pass
            self.snap(self.frames(RNG.uniform(0.12, 0.22)))

    def click(self, e, after=0.15):
        self.move(e)
        for s in (0.9, 0.86):
            self.js("window.__tf.cursor(arguments[0], arguments[1], arguments[2])", self.cx, self.cy, s)
            self.snap()
        self.d.execute_script("arguments[0].click();", e)
        k = self.frames(0.32)
        for i in range(1, k + 1):
            t = i / k
            self.js("window.__tf.ripple(arguments[0], arguments[1], arguments[2], arguments[3]);"
                    "window.__tf.cursor(arguments[0], arguments[1], arguments[4]);",
                    self.cx, self.cy, 6 + 20 * ease(t), 0.9 * (1 - t), 0.86 + 0.14 * min(1, t * 2))
            self.snap()
        self.js("window.__tf.ripple(0,0,0,0)")
        if after:
            self.hold(after)

    def type_text(self, e, text: str):
        self.click(e, after=0.1)
        self.js("arguments[0].focus(); arguments[0].value='';", e)
        typed = ""
        for ch in text:
            typed += ch
            self.js("arguments[0].value=arguments[1]; arguments[0].dispatchEvent(new Event('input',{bubbles:true}));", e, typed)
            delay = RNG.uniform(0.055, 0.13)
            if ch == " ":
                delay += RNG.uniform(0.04, 0.12)
            if ch in "?.," or RNG.random() < 0.04:
                delay += RNG.uniform(0.12, 0.3)
            self.snap(self.frames(delay))

    def scroll_to(self, e, where=0.38, dur=None):
        self.js("window.__tf.hlOff()")
        cur = self.js("return window.scrollY")
        top = self.js("return arguments[0].getBoundingClientRect().top + window.scrollY", e)
        maxy = self.js("return document.documentElement.scrollHeight - window.innerHeight")
        dest = max(0, min(maxy, top - VH * where))
        dist = abs(dest - cur)
        if dist < 8:
            return
        T = dur or min(1.3, 0.5 + dist / 1600)
        k = self.frames(T)
        for i in range(1, k + 1):
            self.js("window.scrollTo(0, arguments[0])", cur + (dest - cur) * ease(i / k))
            self.snap()

    def scroll_top(self):
        cur = self.js("return window.scrollY")
        if cur < 8:
            return
        k = self.frames(min(1.0, 0.45 + cur / 1800))
        for i in range(1, k + 1):
            self.js("window.scrollTo(0, arguments[0])", cur * (1 - ease(i / k)))
            self.snap()

    # ---------- overlays ----------
    def caption(self, text):
        k = self.frames(0.22)
        self.ensure_overlay()
        cur = self.js("return document.getElementById('tf-caption').textContent")
        if cur:
            for i in range(1, 4):
                self.js("window.__tf.caption(null, arguments[0])", 1 - i / 3)
                self.snap()
        for i in range(1, k + 1):
            self.js("window.__tf.caption(arguments[0], arguments[1])", text, i / k)
            self.snap()

    def highlight(self, e, label, hid="a", color=None):
        k = self.frames(0.25)
        for i in range(1, k + 1):
            self.js("window.__tf.hl(arguments[0], arguments[1], arguments[2], arguments[3], arguments[4])", hid, e, label, i / k, color)
            self.snap()

    def unhighlight(self):
        self.js("window.__tf.hlOff()")

    def toast(self, html, secs=0.0, spinner=False):
        k = self.frames(0.2)
        for i in range(1, k + 1):
            self.js("window.__tf.toast(arguments[0], arguments[1])", html, i / k)
            if spinner:
                self.js("window.__tf.spin(arguments[0])", i * 22)
            self.snap()
        if spinner:
            for i in range(self.frames(secs)):
                self.js("window.__tf.spin(arguments[0])", (k + i) * 22)
                self.snap()
        elif secs:
            self.hold(secs)

    def toast_off(self):
        k = self.frames(0.18)
        for i in range(1, k + 1):
            self.js("window.__tf.toast(null, arguments[0])", 1 - i / k)
            self.snap()

    def wait_js(self, cond: str, timeout=240):
        """Wait in REAL time without writing frames: server latency is cut from the video."""
        end = time.time() + timeout
        while time.time() < end:
            if self.js(f"try {{ return !!({cond}); }} catch(e) {{ return false; }}"):
                time.sleep(0.35)
                return
            time.sleep(0.4)
        raise RuntimeError(f"Timed out waiting for: {cond}")

    def close(self):
        self.ff.stdin.close()
        self.ff.wait()


# ---------------- Narration ----------------
def synthesize(tmp: Path) -> dict[str, float]:
    items = [{"key": b["key"], "text": b["say"], "path": str(tmp / f"{b['key']}.wav")} for b in BEATS]
    (tmp / "tts.json").write_text(json.dumps(items), encoding="utf-8")
    ps = f"""
Add-Type -AssemblyName System.Speech
$items = Get-Content '{tmp / 'tts.json'}' -Raw -Encoding UTF8 | ConvertFrom-Json
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('{VOICE}'); $s.Rate = 0; $s.Volume = 100
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($it in $items) {{ $s.SetOutputToWaveFile($it.path, $fmt); $s.Speak($it.text) }}
$s.SetOutputToNull()
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    durs = {}
    for it in items:
        with wave.open(it["path"]) as w:
            durs[it["key"]] = w.getnframes() / w.getframerate()
    return durs


def build_narration(tmp: Path, placements: list[tuple[str, float]], total_secs: float, out: Path):
    rate = 22050
    buf = bytearray(int(total_secs * rate + rate) * 2)
    for key, start in placements:
        with wave.open(str(tmp / f"{key}.wav")) as w:
            pcm = w.readframes(w.getnframes())
        off = int(start * rate) * 2
        end = min(len(buf), off + len(pcm))
        buf[off:end] = pcm[: end - off]
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(buf[: int(total_secs * rate) * 2]))


# ---------------- Demo ----------------
class Demo:
    def __init__(self, rec: Recorder, durs: dict[str, float]):
        self.r = rec
        self.durs = durs
        self.placements: list[tuple[str, float]] = []

    def beat(self, key, actions):
        r = self.r
        start = r.n
        self.placements.append((key, start / FPS + 0.15))
        r.caption(BEAT[key]["caption"])
        actions()
        need = r.frames(self.durs[key] + 0.5)
        if r.n - start < need:
            r.hold((need - (r.n - start)) / FPS)

    # Scene 1
    def s1(self):
        r = self.r

        def intro():
            r.hold(0.6)
            r.type_text(r.el("#username"), "karthick")

        def login():
            r.type_text(r.el("#password"), "test")
            r.hold(0.25)
            r.click(r.el("#submit-btn"), after=0)
            r.wait_js("document.querySelector('#badge-insights') && document.querySelector('#badge-insights').textContent.trim() !== '0' && document.querySelector('#page-body .page-header')")
            r.hold(0.4)

        self.beat("s1_intro", intro)
        self.beat("s1_login", login)

    # Scene 2
    def s2(self):
        r = self.r
        msgs = r.d.execute_async_script(
            "const cb = arguments[arguments.length-1]; fetch('/api/chats/VND-KAV').then(x=>x.json()).then(j=>cb(j.messages||[])).catch(()=>cb([]));")

        def esc(s):
            return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        parts = ['<div class="hd"><div class="av">K</div><div><div class="nm">Kaveri FMCG Wholesale</div>'
                 '<div class="sb">Senthil · Anitha · Arun</div></div></div><div class="bd"><div class="day">TODAY</div>']
        times = ["9:12 AM", "11:40 AM", "2:05 PM", "4:18 PM", "6:02 PM"]
        for i, m in enumerate(msgs[:4]):
            out = m.get("sender_type") == "shopkeeper"
            body = esc(m.get("body"))
            att = (m.get("attachment_path") or "").split("/")[-1]
            inner = ""
            if not out:
                inner += '<div class="who">Anitha · Accounts</div>'
            if m.get("message_type") == "pdf":
                inner += f'<div class="doc"><div class="pdf">PDF</div><div><b>{esc(att)}</b><div style="font-size:10.5px;color:#667781">Tax invoice · 1 page</div></div></div>'
            elif m.get("message_type") == "image" and att:
                inner += f'<img src="/api/sample-file/{esc(att)}" />'
            inner += f'{body}<div class="tm">{times[i]}{" ✓✓" if out else ""}</div>'
            parts.append(f'<div class="m {"o" if out else "i"}">{inner}</div>')
        parts.append('<div class="m o"><div class="vn"><div class="pl"><svg width="12" height="12" viewBox="0 0 12 12">'
                     '<path d="M3 1.5 L10 6 L3 10.5 Z" fill="#fff"/></svg></div><div class="wv"></div>'
                     '<div style="font-size:11px;color:#667781">0:12</div></div>'
                     '<div style="font-size:11.5px;margin-top:4px">INV-1030 · voice note (Tamil)</div>'
                     f'<div class="tm">{times[4]} ✓✓</div></div>')
        parts.append('</div><div class="ft"><div class="ip">Message</div></div>')
        r.js("window.__tf.phone(arguments[0]);", "".join(parts))
        r.js("window.__tf.tag(arguments[0]);",
             "<h3>WhatsApp channel</h3>Supplier chats with Kaveri FMCG: orders, a PDF invoice, delivery receipts and payment proof."
             "<div style='margin-top:10px;font-size:13px;color:#94a3b8'>Simulated phone view of messages stored in TrustFlow AI.</div>")
        n_msgs = r.js("return document.querySelectorAll('#tf-phone .m').length")
        r.hold(0.1)  # let thumbnails load

        def open_phone():
            r.js("window.__tf.cursorOpacity(0)")
            k = r.frames(0.45)
            for i in range(1, k + 1):
                t = ease(i / k)
                r.js("window.__tf.phoneShow(arguments[0], arguments[1])", t, 40 * (1 - t))
                r.snap()
            for m in range(n_msgs - 1):
                r.hold(RNG.uniform(0.35, 0.6))
                for i in range(1, r.frames(0.22) + 1):
                    r.js("window.__tf.msg(arguments[0], arguments[1])", m, i / r.frames(0.22))
                    r.snap()

        def languages():
            for i in range(1, r.frames(0.22) + 1):
                r.js("window.__tf.msg(arguments[0], arguments[1])", n_msgs - 1, i / r.frames(0.22))
                r.snap()
            r.hold(0.3)
            r.js("window.__tf.cursorOpacity(1)")
            r.cx, r.cy = VW * 0.62, VH * 0.82
            r.move(r.js("return document.querySelector('#tf-phone .pl')"), settle=False)
            r.hold(1.2)

        self.beat("s2_whatsapp", open_phone)
        self.beat("s2_languages", languages)
        k = r.frames(0.4)
        for i in range(1, k + 1):
            t = ease(i / k)
            r.js("window.__tf.phoneShow(arguments[0], arguments[1])", 1 - t, 30 * t)
            r.snap()

    # Scene 3
    def s3(self):
        r = self.r

        def overview():
            cards = r.d.find_elements(By.CSS_SELECTOR, "#page-body .kpi-card, #page-body .kpi-grid > div")
            cards = [c for c in cards if c.is_displayed()][:4]
            for c in cards:
                r.move(c)
                r.hold(RNG.uniform(0.3, 0.55))

        def findings():
            banner = r.el(xpath="//div[contains(@class,'callout') and contains(.,'open finding')]")
            r.scroll_to(banner, where=0.25)
            r.move(banner)
            r.highlight(banner, "Detected automatically, nobody asked", color="#dc2626")
            r.hold(1.4)
            r.unhighlight()
            table = r.el(xpath="//table[.//th[contains(.,'Expected vs Actual')]]")
            r.scroll_to(table, where=0.16)

        def evidence():
            cell = r.el(xpath="//table[.//th[contains(.,'Expected vs Actual')]]//tr[contains(.,'Wrong Product')]/td[3]")
            r.move(cell)
            r.highlight(cell, "Expected vs actual")
            r.hold(0.9)
            act = r.el(xpath="//table[.//th[contains(.,'Expected vs Actual')]]//tr[contains(.,'Wrong Product')]/td[6]")
            r.move(act)
            r.highlight(act, "Recommended next step", hid="b", color="#059669")
            r.hold(1.0)
            r.unhighlight()

        self.beat("s3_overview", overview)
        self.beat("s3_findings", findings)
        self.beat("s3_evidence", evidence)

    # Scene 4
    def s4(self):
        r = self.r

        def card(title_part):
            return r.el(xpath=f"//*[@id='page-body']//strong[contains(.,\"{title_part}\")]/ancestor::div[contains(@style,'border-radius:8px;padding:12px')][1]")

        def wrong():
            r.scroll_top()
            r.click(r.el(css="button.nav-item[data-page='ai-insights']"), after=0.4)
            c = card("Wrong Product Delivered on INV-1030")
            r.scroll_to(c, where=0.3)
            r.move(c)
            r.highlight(c, "Critical · ₹2,160 at risk", color="#dc2626")
            r.hold(1.0)

        def price():
            c = card("Unit Price Overcharge on INV-1028")
            r.scroll_to(c, where=0.35)
            r.move(c)
            r.highlight(c, "Price above the agreed PO rate · ₹250", color="#d97706")
            r.hold(0.8)

        def duplicate():
            c = card("Duplicate Payment Alert")
            r.scroll_to(c, where=0.35)
            r.move(c)
            r.highlight(c, "Paid twice · ₹2,400", color="#dc2626")
            r.hold(0.8)

        self.beat("s4_wrong", wrong)
        self.beat("s4_price", price)
        self.beat("s4_duplicate", duplicate)
        r.unhighlight()

    # Scene 5
    def s5(self):
        r = self.r

        def open_ai():
            r.scroll_top()
            r.click(r.el(css="#ai-launcher"), after=0.5)

        def ask():
            r.type_text(r.el(css="#ai-input"), "Why is INV-1028 flagged? What should I do?")
            r.hold(0.25)
            n_before = r.js("return document.querySelectorAll('#ai-messages .ai-msg.assistant').length")
            r.click(r.el(css="#ai-send-btn"), after=0)
            r.hold(0.9)  # "Analyzing records & reasoning..." is visible
            r.wait_js(f"document.querySelectorAll('#ai-messages .ai-msg.assistant').length > {n_before} && !document.querySelector('#ai-messages').innerText.includes('Analyzing records')")
            r.js("const b=document.getElementById('ai-messages'); b.scrollTop = b.scrollHeight;")
            r.hold(0.3)

        def answer():
            bubble = r.el(css="#ai-messages .ai-msg.assistant:last-of-type .ai-bubble")
            r.js("arguments[0].scrollIntoView({block:'start'})", bubble)
            r.move(bubble)
            r.highlight(bubble, "Answered from real records")
            r.hold(1.6)
            r.unhighlight()
            btns = [b for b in bubble.find_elements(By.CSS_SELECTOR, "button") if b.is_displayed()][:3]
            for b in btns:
                r.move(b)
                r.hold(RNG.uniform(0.35, 0.6))

        self.beat("s5_open", open_ai)
        self.beat("s5_ask", ask)
        self.beat("s5_answer", answer)

    # Scene 6
    def s6(self):
        r = self.r
        self.dispute_id = None

        def voice():
            r.click(r.el(css="#ai-panel button[aria-label='Close chat']"), after=0.3)
            r.click(r.el(css="button.nav-item[data-page='disputes']"), after=0.4)
            btn = r.el(xpath="//button[contains(.,'1000260343')]")
            r.move(btn)
            r.hold(0.3)
            before = r.js("return state.disputes.length")
            r.click(btn, after=0)
            r.toast("<div class='tf-spin'></div><div><b>Processing voice note</b><br>SIE Whisper → extract → encode + score</div>",
                    secs=1.4, spinner=True)
            r.wait_js(f"state.disputes.length > {before} && document.body.innerText.includes('received Tata Salt')")
            r.toast_off()
            self.dispute_id = r.js("return state.selectedDisputeId")
            r.hold(0.3)

        def whisper():
            ev = r.el(xpath="//strong[contains(.,'Supporting Evidence')]/..")
            r.scroll_to(ev, where=0.3)
            r.move(ev)
            r.highlight(ev, "SIE Whisper: Tamil transcript", color="#4f46e5")
            r.hold(1.2)

        def match():
            fnd = r.el(xpath="//strong[contains(.,'AI Investigation Findings')]/..")
            r.scroll_to(fnd, where=0.3)
            r.move(fnd)
            r.highlight(fnd, "SIE extract + encode + score: ordered vs received", color="#4f46e5")
            r.hold(1.2)

        def route():
            res = r.el(xpath="//strong[normalize-space()='Recommended Resolution']/..")
            r.scroll_to(res, where=0.35)
            r.move(res)
            r.highlight(res, "Wrong product · ₹2,160 · routed to Kaveri Supply", color="#059669")
            r.hold(1.0)

        self.beat("s6_voice", voice)
        self.beat("s6_whisper", whisper)
        self.beat("s6_match", match)
        self.beat("s6_route", route)
        r.unhighlight()

    # Scene 7
    def s7(self):
        r = self.r

        def approve():
            gate = r.el(xpath="//strong[contains(.,'Human Approval Gate')]/..")
            r.scroll_to(gate, where=0.35)
            r.move(gate)
            r.highlight(gate, "Human approval required", color="#d97706")
            r.hold(0.9)
            r.unhighlight()
            btn = r.el(xpath="//strong[contains(.,'Human Approval Gate')]/..//button[contains(.,'Approve Replacement')]")
            r.move(btn)
            r.hold(0.35)
            r.click(btn, after=0)
            r.wait_js("!document.body.innerText.includes('Human Approval Gate')", timeout=120)
            r.hold(0.3)

        def done():
            info = r.d.execute_async_script(
                "const cb=arguments[arguments.length-1]; fetch('/api/disputes/'+arguments[0]).then(x=>x.json())"
                ".then(d=>cb({ref:((d.actions||[]).find(a=>a.external_ref)||{}).external_ref||'', status:d.status,"
                " audit:(d.audit_logs||d.audit_log||[]).length})).catch(()=>cb({}));", self.dispute_id)
            r.scroll_top()
            hdr = r.el(xpath="//div[contains(@class,'card-title') and contains(.,'%s')]/ancestor::div[contains(@class,'card-header')][1]" % self.dispute_id)
            r.move(hdr)
            r.highlight(hdr, f"Status: {info.get('status') or 'RESOLVED'}", color="#059669")
            ref = info.get("ref") or "REP-…"
            audit = info.get("audit") or 0
            r.toast("<div class='tf-ok'><svg width='12' height='12' viewBox='0 0 12 12'><path d='M2 6.5 5 9 10 3' stroke='#fff' "
                    f"stroke-width='2' fill='none'/></svg></div><div><b>Replacement order {ref}</b> created via supplier API (mock)"
                    f"{f'<br>Audit log: {audit} recorded steps' if audit else '<br>Every step recorded in the audit log'}</div>", secs=2.0)

        self.beat("s7_approve", approve)
        self.beat("s7_done", done)
        r.toast_off()
        r.unhighlight()

    # Scene 8
    def s8(self):
        r = self.r
        models = [("extract", "GLiNER2 large"), ("classify", "GLiNER2.5 Decide"), ("encode", "BGE-M3"),
                  ("score", "R3 rerank"), ("guard", "GLiGuard"), ("audio", "Whisper v3 turbo"), ("vision", "Qwen3.5 4B")]
        chips = "".join(f"<div class='chip'><b>{a}</b>{b}</div>" for a, b in models)
        html = ("<h1>TrustFlow AI</h1><p>Finds the problem before the shopkeeper does, shows the proof, and lets a human decide.</p>"
                f"<div class='chips'>{chips}</div>"
                "<div class='meta'>Built on Superlinked SIE · LangGraph · Flask &nbsp;·&nbsp; Demo sign-in <code>karthick</code> / <code>test</code></div>")

        def close():
            r.js("window.__tf.cursorOpacity(0); window.__tf.caption(null, 0);")
            k = r.frames(0.6)
            for i in range(1, k + 1):
                r.js("window.__tf.outro(arguments[0], arguments[1])", html, ease(i / k))
                r.snap()

        self.beat("s8_close", close)
        r.js("window.__tf.caption(null, 0)")
        r.hold(1.5)


def main():
    out_mp4 = OUT_DIR / "TrustFlow_AI_Demo.mp4"
    tmp = Path(tempfile.mkdtemp(prefix="tf_video_"))
    print("Generating narration...")
    durs = synthesize(tmp)
    print(f"  speech total {sum(durs.values()):.1f}s")

    opts = webdriver.ChromeOptions()
    opts.add_argument("--headless=new")
    opts.add_argument(f"--window-size={VW},{VH}")
    opts.add_argument("--hide-scrollbars")
    opts.add_argument("--mute-audio")
    opts.add_argument("--disable-gpu")
    driver = webdriver.Chrome(options=opts)
    driver.set_script_timeout(60)
    driver.execute_cdp_cmd("Emulation.setDeviceMetricsOverride",
                           {"width": VW, "height": VH, "deviceScaleFactor": DSF, "mobile": False})
    driver.get(BASE + "/logout")
    driver.get(BASE + "/login")
    WebDriverWait(driver, 20).until(lambda d: d.execute_script("return document.readyState") == "complete")
    time.sleep(1.0)  # web fonts

    video_only = tmp / "video.mp4"
    rec = Recorder(driver, video_only)
    demo = Demo(rec, durs)
    try:
        for scene in (demo.s1, demo.s2, demo.s3, demo.s4, demo.s5, demo.s6, demo.s7, demo.s8):
            print(f"Recording {scene.__name__} (t={rec.n / FPS:.1f}s)")
            scene()
    finally:
        rec.close()
        driver.quit()

    total = rec.n / FPS
    print(f"Video length {total:.1f}s; mixing narration...")
    narration = tmp / "narration.wav"
    build_narration(tmp, demo.placements, total, narration)
    subprocess.run([shutil.which("ffmpeg"), "-y", "-loglevel", "error", "-i", str(video_only), "-i", str(narration),
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-16:TP=-1.5",
                    "-movflags", "+faststart", str(out_mp4)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"Saved {out_mp4}")


if __name__ == "__main__":
    main()
