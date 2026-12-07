"""Pehla Kadam demo video: frames drawn with Pillow, encoded with ffmpeg.

    python make_demo.py            -> pehla_kadam_demo.mp4
    python make_demo.py --still 34 -> frame at 34 s as still_34.png (for checking)

Every number and message on screen comes from outputs/ of the final run.
"""
from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 30
OUT = Path(__file__).parent / "pehla_kadam_demo.mp4"
FONTS = Path("C:/Windows/Fonts")

BG = (13, 17, 23)
PANEL = (22, 27, 34)
LINE = (48, 54, 61)
TEXT = (230, 237, 243)
MUTED = (139, 148, 158)
GREEN = (63, 185, 80)
AMBER = (210, 153, 34)
RED = (248, 81, 73)
BLUE = (88, 166, 255)
VIOLET = (188, 140, 255)
WA_IN = (32, 44, 51)       # customer bubble
WA_OUT = (0, 92, 75)       # reply bubble

_font_cache: dict = {}


def font(size, kind="ui"):
    name = {"ui": "segoeui.ttf", "bold": "segoeuib.ttf", "light": "segoeuisl.ttf",
            "mono": "CascadiaMono.ttf"}[kind]
    key = (name, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(str(FONTS / name), size)
    return _font_cache[key]


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def appear(t, start, dur=0.45):
    """0..1 progress of an element that appears at `start` seconds."""
    return ease((t - start) / dur)


def mix(c, a):
    """Colour c faded toward the background by alpha a (fake transparency)."""
    return tuple(int(BG[i] + (c[i] - BG[i]) * a) for i in range(3))


def mixon(c, base, a):
    return tuple(int(base[i] + (c[i] - base[i]) * a) for i in range(3))


def wrap(d, text, f, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if d.textlength(test, font=f) <= width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def text(d, xy, s, f, color, a=1.0, anchor="la"):
    if a <= 0.01:
        return
    d.text(xy, s, font=f, fill=mix(color, a), anchor=anchor)


def rrect(d, box, r, fill, a=1.0, outline=None, width=2):
    if a <= 0.01:
        return
    d.rounded_rectangle(box, r, fill=mix(fill, a),
                        outline=mix(outline, a) if outline else None, width=width)


def check(d, x, y, s, color, a=1.0):
    d.line([(x, y + s * 0.5), (x + s * 0.38, y + s * 0.88), (x + s, y + s * 0.1)],
           fill=mix(color, a), width=max(3, int(s / 6)), joint="curve")


def bubble(d, x, y, w, s, kind, a, f=None, label=None):
    """WhatsApp-style bubble; returns its bottom y."""
    f = f or font(34)
    lines = wrap(d, s, f, w - 56)
    lh = int(f.size * 1.32)
    top_pad = 46 if label else 22
    h = top_pad + lh * len(lines) + 22
    fill = WA_IN if kind == "in" else WA_OUT
    dx = int((1 - a) * (-40 if kind == "in" else 40))
    rrect(d, (x + dx, y, x + dx + w, y + h), 22, fill, a)
    if label:
        text(d, (x + dx + 28, y + 14), label, font(22, "bold"),
             GREEN if kind == "out" else BLUE, a)
    for i, ln in enumerate(lines):
        text(d, (x + dx + 28, y + top_pad + i * lh), ln, f, TEXT, a)
    return y + h


def chip(d, x, y, label, value, color, a, f=None):
    f = f or font(30)
    fb = font(30, "bold")
    w = int(d.textlength(label, font=f) + d.textlength(value, font=fb) + 70)
    rrect(d, (x, y, x + w, y + 64), 32, PANEL, a, outline=mix(color, 1.0), width=2)
    text(d, (x + 28, y + 32), label, f, MUTED, a, anchor="lm")
    text(d, (x + 40 + d.textlength(label, font=f), y + 32), value, fb, color, a, anchor="lm")
    return x + w


def header(d, t, kicker, title, color=GREEN):
    a = appear(t, 0.0, 0.5)
    text(d, (120, 96), kicker.upper(), font(26, "bold"), color, a)
    text(d, (120, 136), title, font(58, "bold"), TEXT, a)


def footer(d, t, s):
    a = appear(t, 0.3, 0.6)
    text(d, (120, H - 70), s, font(26), MUTED, a)


def arrow(d, x1, y1, x2, y2, color, a, width=4):
    if a <= 0.01:
        return
    xe = x1 + (x2 - x1) * a
    ye = y1 + (y2 - y1) * a
    d.line([(x1, y1), (xe, ye)], fill=mix(color, 1.0), width=width)
    if a > 0.95:
        ang = math.atan2(y2 - y1, x2 - x1)
        for s in (-0.5, 0.5):
            d.line([(x2, y2), (x2 - 18 * math.cos(ang + s), y2 - 18 * math.sin(ang + s))],
                   fill=mix(color, 1.0), width=width)


# ----------------------------------------------------------------------------
# scenes: each draws itself at local time t (seconds)
# ----------------------------------------------------------------------------
def s_title(d, t):
    a = appear(t, 0.2, 0.8)
    text(d, (W // 2, 360), "PEHLA KADAM", font(34, "bold"), GREEN, a, "mm")
    text(d, (W // 2, 450), "WhatsApp support triage", font(96, "bold"), TEXT, a, "mm")
    b = appear(t, 1.0, 0.8)
    text(d, (W // 2, 560), "200 Hinglish + English messages  \u2192  8 intents  \u2192  policy-safe replies",
         font(40), MUTED, b, "mm")
    c = appear(t, 2.0, 0.8)
    rrect(d, (W // 2 - 470, 650, W // 2 + 470, 730), 40, PANEL, c, outline=LINE)
    text(d, (W // 2, 690), "No generative LLM decides the label", font(36, "bold"), AMBER, c, "mm")


def s_problem(d, t):
    header(d, t, "The task", "Messy messages, strict rules")
    msgs = [
        ("Pls reply price kya hai spoken english ka", "M001"),
        ("Bhai please stop sending messages thanks", "M009"),
        ("video stop ho gaya beech mein", "hard set"),
        ("login nahi ho raha, aur price bhi bata do", "hard set"),
        ("job nahi chahiye, bas certificate chahiye", "hard set"),
    ]
    y = 260
    for i, (m, tag) in enumerate(msgs):
        a = appear(t, 0.6 + i * 0.55)
        y = bubble(d, 120, y, 900, m, "in", a, label=tag) + 22
    rules = [
        ("8 intents", "payment, refund, job, certificate, price, login, access, STOP"),
        ("STOP", "one line reply, nothing else"),
        ("Refunds", "auto-reversal only, never \u201cinstant\u201d"),
        ("Replies", "under 60 words, same language, no emojis"),
    ]
    yy = 262
    for i, (k, v) in enumerate(rules):
        a = appear(t, 3.6 + i * 0.5)
        lines = wrap(d, v, font(28), 620)
        h = 92 + 36 * len(lines)
        rrect(d, (1110, yy, 1800, yy + h), 18, PANEL, a, outline=LINE)
        text(d, (1140, yy + 22), k, font(32, "bold"), GREEN, a)
        for j, ln in enumerate(lines):
            text(d, (1140, yy + 70 + j * 36), ln, font(28), MUTED, a)
        yy += h + 22


def s_pipeline(d, t):
    header(d, t, "How it works", "Rules + a decision model label it. A library answers it.")
    steps = [
        ("Normalise", "200 rows \u2192 40 texts", BLUE),
        ("Keyword rules", "regex + negation", BLUE),
        ("SubQ Snap", "decision model", AMBER),
        ("Vote + gates", "STOP needs opt_out", RED),
        ("Reply library", "24 situations", VIOLET),
        ("Haiku 5.5", "only if match < 0.40", AMBER),
        ("Output", "intents + replies", GREEN),
    ]
    bw, gap, y = 216, 36, 380
    x0 = (W - (len(steps) * bw + (len(steps) - 1) * gap)) // 2
    for i, (name, sub, col) in enumerate(steps):
        x = x0 + i * (bw + gap)
        a = appear(t, 0.8 + i * 0.7, 0.5)
        lit = clamp((t - (0.8 + i * 0.7)) / 0.5)
        rrect(d, (x, y, x + bw, y + 250), 20, PANEL, a, outline=mixon(col, LINE, lit), width=3)
        d.ellipse((x + 20, y + 22, x + 40, y + 42), fill=mix(col, a))
        for j, ln in enumerate(wrap(d, name, font(30, "bold"), bw - 36)):
            text(d, (x + 20, y + 58 + j * 36), ln, font(30, "bold"), TEXT, a)
        for j, ln in enumerate(wrap(d, sub, font(24), bw - 36)):
            text(d, (x + 20, y + 144 + j * 30), ln, font(24), MUTED, a)
        if i:
            arrow(d, x - gap + 4, y + 125, x - 6, y + 125, MUTED, appear(t, 0.6 + i * 0.7, 0.3), 3)
    a = appear(t, 6.0, 0.6)
    rrect(d, (x0, 700, W - x0, 850), 20, PANEL, a, outline=LINE)
    text(d, (x0 + 36, 730), "Unsure?", font(32, "bold"), RED, a)
    text(d, (x0 + 190, 732), "Low confidence or disagreement goes to a human review queue, with a best guess.",
         font(30), TEXT, a)
    text(d, (x0 + 190, 784), "Snap alone is trusted only at confidence \u2265 0.90.", font(28), MUTED, a)


def _flow(d, t, msg, tag, chips, verdict, reply, reply_label, note=None, start_reply=5.2):
    bubble(d, 120, 250, 1000, msg, "in", appear(t, 0.5), label=tag)
    y = 420
    for i, (lab, val, col) in enumerate(chips):
        a = appear(t, 1.5 + i * 0.8)
        chip(d, 120, y, lab, val, col, a)
        y += 84
    va = appear(t, 1.5 + len(chips) * 0.8 + 0.3)
    vlab, vcol = verdict
    rrect(d, (120, y + 10, 1120, y + 96), 18, PANEL, va, outline=vcol, width=3)
    text(d, (150, y + 53), vlab, font(34, "bold"), vcol, va, anchor="lm")
    ra = appear(t, start_reply, 0.6)
    bottom = bubble(d, 1200, 250, 600, reply, "out", ra, f=font(31), label=reply_label)
    if note:
        na = appear(t, start_reply + 0.9, 0.6)
        ny = bottom + 26
        for i, (ok, s) in enumerate(note):
            a = appear(t, start_reply + 0.9 + i * 0.35, 0.4)
            if ok:
                check(d, 1210, ny + 6, 26, GREEN, a)
            text(d, (1252, ny), s, font(27), TEXT if ok else MUTED, a)
            ny += 42


def s_price(d, t):
    header(d, t, "Example 1 \u00b7 easy", "Rules and Snap agree, the library answers")
    _flow(d, t, "Pls reply price kya hai spoken english ka", "M001",
          [("Keyword rules", "price_question", BLUE),
           ("SubQ Snap", "price_question \u00b7 1.00", AMBER)],
          ("auto \u00b7 2 voters agree  \u2192  price_question", GREEN),
          "Har course Rs 249 ka hai, aur Data Analytics Pro Rs 1,499 ka hai.",
          "LIBRARY REPLY \u00b7 match 1.00",
          note=[(True, "Hinglish in, Hinglish out"), (True, "only policy prices"), (True, "no LLM call")],
          start_reply=4.4)


def s_trap(d, t):
    header(d, t, "Example 2 \u00b7 trap", "\u201cstop\u201d is not always an opt-out", RED)
    _flow(d, t, "video stop ho gaya beech mein", "hard set \u00b7 H037",
          [("Keyword rules", "STOP rule fires", RED),
           ("Snap: opt_out?", "0.00  (no)", GREEN),
           ("SubQ Snap", "course_access \u00b7 1.00", AMBER)],
          ("STOP overruled  \u2192  course_access", GREEN),
          "Please internet check kijiye aur app update kijiye. Phir bhi video ya audio na chale to "
          "course aur lesson ka naam bhejiye, hum check karenge.",
          "LIBRARY REPLY",
          note=[(True, "customer is NOT unsubscribed"), (True, "first run got this wrong; the STOP gate fixed it")],
          start_reply=5.4)


def s_two(d, t):
    header(d, t, "Example 3 \u00b7 two questions", "Answer both, in the customer\u2019s order", VIOLET)
    _flow(d, t, "login nahi ho raha, aur price bhi bata do", "hard set \u00b7 H052",
          [("Topics raised", "login 1.00 \u00b7 price 1.00", VIOLET),
           ("Library match", "0.06  (weak, < 0.40)", AMBER),
           ("Claude Haiku 5.5", "drafts the reply", AMBER)],
          ("checked reply  \u2192  login first, then price", GREEN),
          "Login mein problem ke liye, pehle 'Forgot password' try kijiye aur spam folder check kijiye. "
          "OTP na aaye to 2 minute baad resend kijiye. Registered number bhejiye, hum check karenge. "
          "Har course Rs 249 ka hai, aur Data Analytics Pro Rs 1,499 ka hai.",
          "HAIKU 5.5 REPLY \u00b7 checked",
          note=[(True, "\u2264 60 words, no emoji, policy prices only"),
                (True, "Snap check: answers everything = 1.00")],
          start_reply=5.4)


TERM = [
    ("$ python pipeline/pipeline.py --replay --out outputs/replay_main", TEXT, 0.0),
    ("replay mode: saved responses from replay_data/, no API calls", MUTED, 2.6),
    ("200 messages -> 40 unique texts", MUTED, 3.0),
    ("generator claude: 0 calls, 0 accepted, 0 rejected", MUTED, 3.4),
    ("status: {'auto': 167, 'hard_stop': 33}", GREEN, 3.8),
    ("", TEXT, 4.2),
    ("$ python hard_set/score_hardset.py outputs/replay_hard/results.csv", TEXT, 4.6),
    ("| **total** | 62 | 59/62 | 3 to review | 0 silent wrong |", GREEN, 7.0),
]


def s_terminal(d, t):
    header(d, t, "Try it", "Runs without API keys: replay the saved responses")
    rrect(d, (120, 250, W - 120, 900), 18, (1, 4, 9), 1.0, outline=LINE)
    for i, c in enumerate((RED, AMBER, GREEN)):
        d.ellipse((150 + i * 34, 274, 170 + i * 34, 294), fill=c)
    f = font(32, "mono")
    y = 340
    for s, col, start in TERM:
        if t < start + 0.3:
            break
        if s.startswith("$"):
            n = int(clamp((t - start - 0.3) / 1.8) * len(s))
            shown = s[:n]
            text(d, (170, y), shown, f, col)
            if n < len(s) and int(t * 3) % 2 == 0:
                cx = 170 + d.textlength(shown, font=f)
                d.rectangle((cx + 2, y + 4, cx + 18, y + 38), fill=TEXT)
        else:
            text(d, (170, y), s, f, col, appear(t, start, 0.25))
        y += 58
    footer(d, t, "Same results as the live run, byte for byte. New messages need your own SubQ + Anthropic keys.")


def s_results(d, t):
    header(d, t, "Results", "Accurate, cautious, cheap")
    cards = [
        ("200 / 200", "main set correct", "vs labels we wrote", GREEN, 200),
        ("59 / 62", "hard set correct", "3 sent to review", GREEN, 59),
        ("0", "wrong labels", "that skipped review", GREEN, 0),
        ("\u20b97.70", "per 1,000 messages", "SubQ Snap, no dedupe", AMBER, None),
        ("\u20b90.015", "per Haiku reply", "only on weak matches", AMBER, None),
        ("7 / 7", "Haiku replies", "passed every check", VIOLET, 7),
    ]
    cw, ch, gx, gy = 520, 230, 40, 40
    x0, y0 = (W - (3 * cw + 2 * gx)) // 2, 270
    for i, (big, l1, l2, col, n) in enumerate(cards):
        x = x0 + (i % 3) * (cw + gx)
        y = y0 + (i // 3) * (ch + gy)
        a = appear(t, 0.6 + i * 0.4, 0.5)
        rrect(d, (x, y, x + cw, y + ch), 22, PANEL, a, outline=LINE)
        shown = big
        if n is not None and "/" in big:
            k = int(round(n * ease((t - 0.6 - i * 0.4) / 1.2)))
            shown = f"{k} / {big.split('/')[1].strip()}"
        text(d, (x + 36, y + 34), shown, font(76, "bold"), col, a)
        text(d, (x + 36, y + 138), l1, font(32, "bold"), TEXT, a)
        text(d, (x + 36, y + 180), l2, font(26), MUTED, a)
    footer(d, t, "Honest limit: the gold labels and the hard set were written by us, not by Pehla Kadam.")


def s_outro(d, t):
    a = appear(t, 0.2, 0.8)
    text(d, (W // 2, 380), "Pehla Kadam support triage", font(76, "bold"), TEXT, a, "mm")
    b = appear(t, 0.9, 0.8)
    rrect(d, (W // 2 - 620, 470, W // 2 + 620, 560), 45, PANEL, b, outline=GREEN)
    text(d, (W // 2, 515), "github.com/keval215/pehla-kadam-support-triage", font(42, "bold"), GREEN, b, "mm")
    c = appear(t, 1.7, 0.8)
    text(d, (W // 2, 640), "python pipeline/pipeline.py --replay", font(36, "mono"), TEXT, c, "mm")
    text(d, (W // 2, 700), "README \u00b7 pipeline diagram \u00b7 hard set \u00b7 43 offline tests",
         font(30), MUTED, c, "mm")


SCENES = [(s_title, 5.0), (s_problem, 8.5), (s_pipeline, 10.0), (s_price, 8.5), (s_trap, 10.0),
          (s_two, 10.5), (s_terminal, 10.0), (s_results, 9.0), (s_outro, 6.0)]
FADE = 0.4


def frame_at(T: float) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    start = 0.0
    for fn, dur in SCENES:
        if T < start + dur:
            t = T - start
            fn(d, t)
            # progress bar
            total = sum(x for _, x in SCENES)
            d.rectangle((0, H - 6, int(W * T / total), H), fill=GREEN)
            # fade in/out at scene edges
            fade = min(clamp(t / FADE), clamp((dur - t) / FADE))
            if fade < 1:
                img = Image.blend(Image.new("RGB", (W, H), BG), img, fade)
            return img
        start += dur
    return img


def main():
    total = sum(x for _, x in SCENES)
    if "--still" in sys.argv:
        s = float(sys.argv[sys.argv.index("--still") + 1])
        p = Path(__file__).parent / f"still_{s:g}.png"
        frame_at(s).save(p)
        print(p)
        return
    n = int(total * FPS)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium",
           "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUT)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(frame_at(i / FPS).tobytes())
        if i % (FPS * 10) == 0:
            print(f"{i / FPS:5.1f}s / {total:.1f}s", flush=True)
    proc.stdin.close()
    proc.wait()
    print(f"wrote {OUT} ({total:.1f}s, {n} frames)")


if __name__ == "__main__":
    main()
