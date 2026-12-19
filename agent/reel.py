"""Builds a 1080x1920 vertical Reel (MP4) from product photos using Pillow + ffmpeg."""
import glob, os, random, subprocess, tempfile
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
IVORY, ESPRESSO, BRASS = (250, 246, 240), (36, 23, 17), (184, 134, 59)
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def font(path, size):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def wrap(draw, text, fnt, max_w, max_lines=3):
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=fnt) <= max_w:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def background(photo):
    """Blurred, darkened fill of the photo behind a sharp, centred copy. Plain ivory if no photo."""
    if photo is None:
        return Image.new("RGB", (W, H), IVORY)
    bg = photo.copy()
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1))
    l, t = (bg.width - W) // 2, (bg.height - H) // 2
    bg = bg.crop((l, t, l + W, t + H)).filter(ImageFilter.GaussianBlur(45))
    canvas = Image.blend(bg, Image.new("RGB", (W, H), ESPRESSO), 0.45)
    fg = photo.copy()
    fg.thumbnail((980, 840))
    canvas.paste(fg, ((W - fg.width) // 2, 500 + (840 - fg.height) // 2))
    return canvas


def overlay(title, sub, photo_present):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    if photo_present:
        for y in range(0, 520):
            d.line([(0, y), (W, y)], fill=(*ESPRESSO, int(215 * (1 - y / 520))))
        for y in range(1340, H):
            d.line([(0, y), (W, y)], fill=(*ESPRESSO, int(220 * min(1, (y - 1340) / 120))))
    fg = IVORY if photo_present else ESPRESSO
    d.text((W / 2, 150), "FLAME  &  FONDUE", font=font(SANS, 38), fill=BRASS, anchor="mm")
    tf = font(SERIF, 68)
    y = 250
    for ln in wrap(d, title, tf, W - 140):
        d.text((W / 2, y), ln, font=tf, fill=fg, anchor="mt")
        y += 84
    if sub:
        d.text((W / 2, 1410), sub, font=font(SANS, 62), fill=BRASS, anchor="mm")
    d.text((W / 2, 1490), "Pre-order on WhatsApp  |  Link in bio", font=font(SANS, 32), fill=fg, anchor="mm")
    return ov


def end_card(tagline):
    img = Image.new("RGB", (W, H), ESPRESSO)
    d = ImageDraw.Draw(img)
    d.rectangle([50, 50, W - 50, H - 50], outline=BRASS, width=5)
    d.text((W / 2, 760), "FLAME  &  FONDUE", font=font(SANS, 54), fill=BRASS, anchor="mm")
    d.ellipse([W / 2 - 10, 830, W / 2 + 10, 850], fill=BRASS)
    d.text((W / 2, 960), tagline, font=font(SERIF, 62), fill=IVORY, anchor="mm")
    d.text((W / 2, 1100), "Pre-order on WhatsApp", font=font(SANS, 40), fill=BRASS, anchor="mm")
    d.text((W / 2, 1170), "Link in bio", font=font(SANS, 40), fill=IVORY, anchor="mm")
    return img


def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def build_reel(out_path, scenes, tagline, music_dir=None):
    """scenes: list of {"photo": PIL.Image|None, "title": str, "sub": str}"""
    out_abs = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        secs = 6.0 if len(scenes) == 1 else 3.5
        clips = []
        for i, sc in enumerate(scenes):
            photo = sc["photo"].convert("RGB") if sc.get("photo") is not None else None
            bg = os.path.join(tmp, f"bg{i}.jpg")
            ov = os.path.join(tmp, f"ov{i}.png")
            background(photo).save(bg, quality=95)
            overlay(sc["title"], sc.get("sub", ""), photo is not None).save(ov)
            frames = int(secs * 30)
            clip = os.path.join(tmp, f"clip{i}.mp4")
            run([
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", bg, "-loop", "1", "-framerate", "30", "-i", ov,
                "-filter_complex",
                f"[0:v]scale=2160:3840,zoompan=z='min(zoom+0.0006,1.09)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                f":d={frames}:s={W}x{H}:fps=30[bg];[bg][1:v]overlay=0:0:shortest=1,format=yuv420p,"
                f"fade=t=in:st=0:d=0.4,fade=t=out:st={secs-0.4}:d=0.4[v]",
                "-map", "[v]", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", clip,
            ])
            clips.append(clip)

        end_img = os.path.join(tmp, "end.jpg")
        end_clip = os.path.join(tmp, "end.mp4")
        end_card(tagline).save(end_img, quality=95)
        run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-loop", "1", "-t", "2.5", "-framerate", "30", "-i", end_img,
            "-vf", "fade=t=in:st=0:d=0.4,format=yuv420p",
            "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", end_clip,
        ])
        clips.append(end_clip)

        lst = os.path.join(tmp, "list.txt")
        with open(lst, "w") as f:
            f.writelines(f"file '{c}'\n" for c in clips)

        tracks = glob.glob(os.path.join(music_dir, "*.mp3")) if music_dir else []
        audio = (
            ["-stream_loop", "-1", "-i", random.choice(tracks)]
            if tracks
            else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        )
        run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", lst, *audio,
            "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart", out_abs,
        ])
    return out_path
