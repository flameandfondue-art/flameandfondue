"""Flame and Fondue Instagram agent.

Usage (POST_FORMAT=reel by default, image for static cards):
  python agent/post.py prepare   # pick product, write caption, build reel/image -> out/next.json
  python agent/post.py publish   # publish out/next.json to Instagram, append to posted_log.json
Set DRY_RUN=1 to skip real publishing.
"""

import csv, io, json, os, random, re, sys, time, datetime
import requests
from PIL import Image
from cards import make_card
from reel import build_reel
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

DRIVE_TO_POST = os.environ.get("GDRIVE_TO_POST_FOLDER_ID", "")
DRIVE_POSTED = os.environ.get("GDRIVE_POSTED_FOLDER_ID", "")


def drive_service():
    raw = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "")
    if not raw or not DRIVE_TO_POST:
        return None
    creds = service_account.Credentials.from_service_account_info(
        json.loads(raw),
        scopes=["https://www.googleapis.com/auth/drive"],
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def fetch_drive_reel(dest_path):
    svc = drive_service()
    if not svc:
        return None
    q = f"'{DRIVE_TO_POST}' in parents and mimeType='video/mp4' and trashed=false"
    files = svc.files().list(q=q, pageSize=1, orderBy="createdTime", fields="files(id,name)").execute().get("files", [])
    if not files:
        return None
    f = files[0]
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    req = svc.files().get_media(fileId=f["id"])
    with io.FileIO(dest_path, "wb") as fh:
        dl = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = dl.next_chunk()
    return {"id": f["id"], "name": f["name"]}


def move_drive_file(file_id):
    svc = drive_service()
    if not svc or not file_id or not DRIVE_POSTED:
        return
    svc.files().update(
        fileId=file_id,
        addParents=DRIVE_POSTED,
        removeParents=DRIVE_TO_POST,
        fields="id,parents",
    ).execute()


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "posted_log.json")
NEXT = os.path.join(ROOT, "out", "next.json")
GRAPH = "https://graph.facebook.com/v21.0"

BRAND = os.environ.get("BRAND_NAME", "Flame and Fondue")
TAGLINE = os.environ.get("TAGLINE", "Warmth you can taste")
SITE = os.environ.get("SITE_URL", "https://flameandfondue.web.app")
CORE_TAGS = ["#flameandfondue", "#gourmetcandles", "#candlesofinstagram", "#homefragrance", "#giftideas"]

ANGLES = [
    "product spotlight: describe the mood and scent experience",
    "gifting: why this candle makes a thoughtful gift, mention the Gifting Note option",
    "cozy evening ritual: a short relatable scene featuring this candle",
    "pack of 6 / variety: invite people to try several scents (only if relevant, otherwise spotlight)",
    "pre-order nudge: warm, low-pressure call to pre-order on WhatsApp",
]


def load_log():
    if os.path.exists(LOG):
        with open(LOG, encoding="utf-8") as f:
            return json.load(f)
    return []


def pick(row, *names):
    low = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    for n in names:
        if low.get(n):
            return low[n]
    return ""


def load_catalog():
    r = requests.get(os.environ["CATALOG_CSV_URL"], timeout=30)
    r.raise_for_status()
    items = []
    for row in csv.DictReader(io.StringIO(r.content.decode("utf-8"))):
        name = pick(row, "name", "title", "product", "product_name")
        if not name:
            continue
        active = pick(row, "active", "available", "visible", "show").lower()
        if active in ("false", "no", "0", "hidden") or pick(row, "in_stock").lower() == "false":
            continue
        price = pick(row, "price_inr", "price", "mrp")
        if price and re.fullmatch(r"[\d,.]+", price):
            price = "₹" + price
        included = [x.split(":")[0].strip() for x in pick(row, "included_skus").split(",") if x.strip()]
        items.append({
            "sku": pick(row, "sku_id", "sku", "id") or name,
            "name": name,
            "price": price,
            "desc": pick(row, "tagline", "description", "notes", "scent"),
            "image_url": pick(row, "image_url"),
            "included": included,
        })
    if not items:
        sys.exit("No products found in catalog CSV (check column names: name, price, sku).")
    return items


def choose(items, log):
    last = {}
    for e in log:
        last[e["sku"]] = e["date"]
    items = sorted(items, key=lambda p: (last.get(p["sku"], ""), random.random()))
    return items[0]


TEMPLATES = [
    "{name} is here to turn any evening into something warm and special. {price}Pre-order yours on WhatsApp, link in bio.",
    "Light it, breathe in, slow down. {name} brings dessert-inspired warmth to your space. {price}Pre-order via the link in bio.",
    "Looking for a gift that feels thoughtful? {name} comes with a personal Gifting Note option. {price}Pre-order on WhatsApp, link in bio.",
    "Cozy nights call for {name}. {price}Tap the link in bio to pre-order on WhatsApp.",
    "Warmth you can taste: meet {name}. {price}Pre-order today, link in bio.",
]
TAG_POOL = [
    "#candlelover", "#cozyvibes", "#homedecor", "#handmadecandles", "#scentedcandles", "#candlegift",
    "#giftsforher", "#hyderabad", "#smallbusinessindia", "#shopsmall", "#aromatherapy", "#cozyhome",
    "#dessertcandles", "#candlebusiness", "#madeinindia",
]


def template_caption(p, n):
    price = f"Just {p['price']}. " if p["price"] else ""
    caption = TEMPLATES[n % len(TEMPLATES)].format(name=p["name"], price=price)
    rng = random.Random(n)
    return caption, CORE_TAGS + rng.sample(TAG_POOL, 10)


def write_caption(p, angle, n=0):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return template_caption(p, n)
    prompt = f"""You write Instagram posts for {BRAND}, a gourmet candle brand. Tagline: "{TAGLINE}". Site: {SITE}.
Product: {p['name']} {('- ' + p['price']) if p['price'] else ''} {('- ' + p['desc']) if p['desc'] else ''}
Angle: {angle}

Rules: warm, sensory, concise (40-80 words), 1-2 emojis max. Orders are pre-orders via WhatsApp; end with a call to action pointing to the link in bio.
Never state stock counts, never invent discounts or health claims, only use the price given.
Return ONLY JSON: {{"caption": "...", "hashtags": ["#tag", ... 10 to 12 relevant tags, mix broad and niche, no spaces in tags]}}"""
    try:
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{os.environ.get('GEMINI_MODEL', 'gemini-flash-latest')}:generateContent",
            headers={"x-goog-api-key": key, "content-type": "application/json"},
            json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json"}},
            timeout=60,
        )
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        data = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip())
        tags = []
        for t in CORE_TAGS + data.get("hashtags", []):
            t = "#" + re.sub(r"[^\w]", "", t.lstrip("#"))
            if len(t) > 1 and t.lower() not in [x.lower() for x in tags]:
                tags.append(t)
        return data["caption"].strip(), tags[:20]
    except Exception as e:
        print("Gemini failed, using template caption:", e)
        return template_caption(p, n)


def fetch_photo(url):
    if not url:
        return None
    try:
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            base = Image.new("RGB", img.size, (250, 246, 240))
            base.paste(img, mask=img.split()[-1])
            return base
        return img.convert("RGB")
    except Exception as e:
        print("Could not fetch photo", url, e)
        return None


def prepare():
    log = load_log()
    items = load_catalog()
    p = choose(items, log)
    by_sku = {i["sku"]: i for i in items}
    angle = ANGLES[len(log) % len(ANGLES)]
    today = datetime.date.today().isoformat()
    base = f"{today}-{len(log)+1:04d}"
    repo = os.environ.get("GITHUB_REPOSITORY", "OWNER/REPO")
    media_dir = os.path.join(ROOT, "out", "media")
    os.makedirs(media_dir, exist_ok=True)

    media_type, fname = "IMAGE", base + ".jpg"
    drive_file = None
    caption_hint = p["name"]

    if os.environ.get("POST_FORMAT", "reel") == "reel":
        mp4_path = os.path.join(media_dir, base + ".mp4")
        drive_file = fetch_drive_reel(mp4_path)
        if drive_file:
            fname = base + ".mp4"
            media_type = "REELS"
            caption_hint = f"{p['name']} (video file: {drive_file['name']})"
        else:
            try:
                scenes = [{"photo": fetch_photo(p["image_url"]), "title": p["name"], "sub": p["price"]}]
                for sku in dict.fromkeys(p["included"]):
                    inc = by_sku.get(sku)
                    if inc and sku != p["sku"] and len(scenes) < 4:
                        scenes.append({
                            "photo": fetch_photo(inc["image_url"]),
                            "title": inc["name"],
                            "sub": (inc["desc"] or "")[:44],
                        })
                fname = base + ".mp4"
                build_reel(mp4_path, scenes, TAGLINE, os.path.join(ROOT, "assets", "music"))
                media_type = "REELS"
            except Exception as e:
                print("Reel build failed, falling back to image card:", e)
                fname = base + ".jpg"

    if media_type == "IMAGE":
        make_card(os.path.join(media_dir, fname), p["name"], p["price"], TAGLINE, dark=(len(log) % 2 == 1))

    # Optional: pass caption_hint into write_caption if you update its signature
    caption, tags = write_caption(p, angle, len(log))

    payload = {
        "sku": p["sku"],
        "name": p["name"],
        "date": today,
        "media_type": media_type,
        "media_url": f"https://raw.githubusercontent.com/{repo}/media/{fname}",
        "drive_file_id": drive_file["id"] if drive_file else None,
        "caption": caption + "\n\n.\n.\n" + " ".join(tags),
    }
    os.makedirs(os.path.dirname(NEXT), exist_ok=True)
    with open(NEXT, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def graph(method, path, **params):
    params["access_token"] = os.environ["IG_ACCESS_TOKEN"]
    r = requests.request(
        method,
        f"{GRAPH}/{path}",
        data=params if method == "POST" else None,
        params=params if method == "GET" else None,
        timeout=60,
    )
    if not r.ok:
        sys.exit(f"Instagram API error {r.status_code}: {r.text}")
    return r.json()


def publish():
    with open(NEXT, encoding="utf-8") as f:
        post = json.load(f)
    if os.environ.get("DRY_RUN") == "1":
        print("DRY RUN - not publishing.")
        return
    ig = os.environ["IG_USER_ID"]
    reel = post["media_type"] == "REELS"
    for _ in range(12):
        try:
            check = requests.get(post["media_url"], headers={"Range": "bytes=0-0"}, timeout=20, stream=True)
            ok = check.ok
            check.close()
            if ok:
                break
        except Exception:
            pass
        time.sleep(10)
    if reel:
        c = graph(
            "POST", f"{ig}/media",
            media_type="REELS",
            video_url=post["media_url"],
            caption=post["caption"],
            share_to_feed="true",
        )["id"]
    else:
        c = graph("POST", f"{ig}/media", image_url=post["media_url"], caption=post["caption"])["id"]
    for _ in range(60 if reel else 12):
        status = graph("GET", c, fields="status_code").get("status_code")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            sys.exit(f"Media container failed: {status}")
        time.sleep(8)
    media_id = graph("POST", f"{ig}/media_publish", creation_id=c)["id"]
    log = load_log()
    log.append({
        "sku": post["sku"],
        "date": post["date"],
        "media_id": media_id,
        "posted_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })
    with open(LOG, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
    move_drive_file(post.get("drive_file_id"))
    print("Published:", media_id)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "prepare"
    if cmd == "prepare":
        prepare()
    elif cmd == "publish":
        publish()
    else:
        sys.exit(f"Unknown command: {cmd}")
