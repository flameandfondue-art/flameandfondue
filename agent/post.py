"""Flame and Fondue Instagram agent.

Usage:
  python agent/post.py prepare   # check Google Drive for .mp4; skip if empty; write out/next.json
  python agent/post.py publish   # publish out/next.json to Instagram, append to posted_log.json
Set DRY_RUN=1 to skip real publishing.
"""

import csv, io, json, os, random, re, sys, time, datetime
from urllib.parse import quote_plus
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "posted_log.json")
NEXT = os.path.join(ROOT, "out", "next.json")
GRAPH = "https://graph.facebook.com/v21.0"

BRAND = os.environ.get("BRAND_NAME", "Flame and Fondue")
TAGLINE = os.environ.get("TAGLINE", "Warmth you can taste")
SITE = os.environ.get("SITE_URL", "https://flameandfondue.in").rstrip("/")
DM_KEYWORD = os.environ.get("DM_KEYWORD", "LINK").strip() or "LINK"

# Strictly edible gourmet candles (except the wick). No soy / scented tags.
CORE_TAGS = [
    "#flameandfondue",
    "#ediblecandles",
    "#gourmetcandles",
    "#christmas",
    "#newyear",
    "#valentinesday",
    "#corporategifts",
    "#romanticdates",
    "#houseparties",
]

TAG_POOL = [
    "#dessertcandles",
    "#edibleart",
    "#christmasgifts",
    "#newyearparty",
    "#valentinegifts",
    "#datenightideas",
    "#corporatehampers",
    "#housepartyideas",
    "#giftideas",
    "#giftsforher",
    "#giftsforhim",
    "#hyderabad",
    "#smallbusinessindia",
    "#shopsmall",
    "#madeinindia",
]

BANNED_TAG_WORDS = (
    "scented",
    "soy",
    "beeswax",
    "paraffin",
    "aromatherapy",
    "homefragrance",
    "fragrance",
    "perfume",
)

ANGLES = [
    "edible experience: highlight that every part is edible except the wick — rich, dessert-inspired indulgence",
    "gifting: thoughtful edible gift for Christmas, New Year, Valentine's Day, or corporate gifting (mention the Gifting Note option)",
    "date night / house party: a cozy, memorable centerpiece for romantic dates and house parties",
    "pack of 6 / variety: invite people to try all flavors together",
    "pre-order nudge: warm, low-pressure call to comment the keyword for a DM link or tap the link in bio",
]

TEMPLATES = [
    "{name} is a gourmet edible candle — completely edible except the wick. {price}Comment \"{kw}\" for the direct cart link in your DMs, or tap the link in bio.",
    "Light it, enjoy the moment, then eat it! {name} is purely edible (only the wick isn't). {price}Comment \"{kw}\" and we'll DM your cart link (or check the link in bio).",
    "Looking for a unique gift for Christmas, New Year, Valentine's, or corporate gifting? {name} is 100% edible except the wick. {price}Comment \"{kw}\" for the DM link, or tap the link in bio.",
    "Romantic dates and house parties just got sweeter with {name} — an edible gourmet treat (except the wick). {price}Comment \"{kw}\" to get the link in DMs or shop via bio.",
]


def get_drive_folders():
    return (
        os.environ.get("GDRIVE_TO_POST_FOLDER_ID", ""),
        os.environ.get("GDRIVE_POSTED_FOLDER_ID", ""),
    )


def drive_service():
    drive_to_post, _ = get_drive_folders()
    raw = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "")
    if not raw or not drive_to_post:
        return None
    creds = service_account.Credentials.from_service_account_info(
        json.loads(raw),
        scopes=["https://www.googleapis.com/auth/drive"],
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def fetch_drive_reel(dest_path):
    drive_to_post, _ = get_drive_folders()
    svc = drive_service()
    if not svc:
        return None
    q = f"'{drive_to_post}' in parents and mimeType='video/mp4' and trashed=false"
    files = svc.files().list(
        q=q, pageSize=1, orderBy="createdTime", fields="files(id,name)"
    ).execute().get("files", [])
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
    drive_to_post, drive_posted = get_drive_folders()
    svc = drive_service()
    if not svc or not file_id or not drive_posted or not drive_to_post:
        return
    svc.files().update(
        fileId=file_id,
        addParents=drive_posted,
        removeParents=drive_to_post,
        fields="id,parents",
    ).execute()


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


def cart_url_for(p):
    return p.get("cart_url") or f"{SITE}/?sku={quote_plus(p['sku'])}"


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
        items.append({
            "sku": pick(row, "sku_id", "sku", "id") or name,
            "name": name,
            "price": price,
            "desc": pick(row, "tagline", "description", "notes"),
            "cart_url": pick(row, "cart_url", "product_url", "url"),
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


def clean_tags(raw_tags):
    tags = []
    for t in CORE_TAGS + list(raw_tags or []):
        t = "#" + re.sub(r"[^\w]", "", str(t).lstrip("#"))
        low = t.lower()
        if len(t) <= 1:
            continue
        if any(b in low for b in BANNED_TAG_WORDS):
            continue
        if low not in [x.lower() for x in tags]:
            tags.append(t)
    return tags[:22]


def template_caption(p, n):
    price = f"Just {p['price']}. " if p["price"] else ""
    url = cart_url_for(p)
    caption = TEMPLATES[n % len(TEMPLATES)].format(
        name=p["name"], price=price, cart_url=url, kw=DM_KEYWORD
    )
    rng = random.Random(n)
    return caption, clean_tags(rng.sample(TAG_POOL, 6))


def write_caption(p, angle, n=0):
    key = os.environ.get("GEMINI_API_KEY")
    url = cart_url_for(p)
    if not key:
        return template_caption(p, n)
    prompt = f"""You write Instagram Reels captions for {BRAND}. Tagline: "{TAGLINE}".
Product: {p['name']} {('- ' + p['price']) if p['price'] else ''} {('- ' + p['desc']) if p['desc'] else ''}
Direct cart link: {url}
DM automation keyword: {DM_KEYWORD}
Angle: {angle}

CRITICAL PRODUCT FACTS:
- These are 100% EDIBLE gourmet candles. Everything is edible EXCEPT the wick.
- They are NOT soy candles and NOT scented candles.
- NEVER use the words: soy, scented, fragrance, aromatherapy, beeswax, paraffin.

Rules: warm, appetizing, concise (40-80 words), 1-2 emojis max.
End with a call to action telling viewers to comment "{DM_KEYWORD}" so DM automation can send the clickable cart link ({url}), or tap the link in bio.
Do not invent discounts, stock counts, or health claims. Only use the price given.
Return ONLY JSON: {{"caption": "...", "hashtags": ["#tag", ... 6 to 8 relevant tags focusing on edible treats, Christmas, New Year, Valentine's Day, corporate gifts, romantic dates, and house parties]}}"""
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
        caption = data["caption"].strip()
        if re.search(rf"\b{re.escape(DM_KEYWORD)}\b", caption, flags=re.I) is None:
            caption += f'\n\nComment "{DM_KEYWORD}" for the cart link in DMs (or tap the link in bio).'
        if url not in caption:
            caption += f"\nCart: {url}"
        return caption, clean_tags(data.get("hashtags", []))
    except Exception as e:
        print("Gemini failed, using template caption:", e)
        return template_caption(p, n)


def prepare():
    os.makedirs(os.path.dirname(NEXT), exist_ok=True)
    log = load_log()
    today = datetime.date.today().isoformat()
    suffix = int(time.time()) % 10000
    base = f"{today}-{len(log)+1:04d}-{suffix:04d}"
    repo = os.environ.get("GITHUB_REPOSITORY", "OWNER/REPO")
    media_dir = os.path.join(ROOT, "out", "media")
    os.makedirs(media_dir, exist_ok=True)

    fname = base + ".mp4"
    mp4_path = os.path.join(media_dir, fname)
    drive_file = fetch_drive_reel(mp4_path)

    if not drive_file:
        payload = {"skip": True, "reason": "No .mp4 found in Google Drive to-post folder."}
        with open(NEXT, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        print(json.dumps(payload, indent=2))
        return

    items = load_catalog()
    p = choose(items, log)
    angle = ANGLES[len(log) % len(ANGLES)]
    caption, tags = write_caption(p, angle, len(log))
    cart_url = cart_url_for(p)

    payload = {
        "skip": False,
        "sku": p["sku"],
        "name": p["name"],
        "date": today,
        "media_type": "REELS",
        "media_url": f"https://raw.githubusercontent.com/{repo}/media/{fname}",
        "cart_url": cart_url,
        "dm_keyword": DM_KEYWORD,
        "drive_file_id": drive_file["id"],
        "caption": caption + "\n\n.\n.\n" + " ".join(tags),
    }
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
    if post.get("skip"):
        print("Skipping publish:", post.get("reason", "no video in Drive"))
        return
    if os.environ.get("DRY_RUN") == "1":
        print("DRY RUN - not publishing.")
        return

    ig = os.environ["IG_USER_ID"]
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

    c = graph(
        "POST", f"{ig}/media",
        media_type="REELS",
        video_url=post["media_url"],
        caption=post["caption"],
        share_to_feed="true",
    )["id"]

    for _ in range(60):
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
        "name": post.get("name", ""),
        "cart_url": post.get("cart_url", ""),
        "dm_keyword": post.get("dm_keyword", DM_KEYWORD),
        "date": post["date"],
        "media_id": media_id,
        "posted_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    })
    with open(LOG, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
    if os.environ.get("DRY_RUN") != "1":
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
