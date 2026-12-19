"""Flame and Fondue Instagram agent.

Usage:
  python agent/post.py prepare   # pick product, write caption, render image -> out/next.json
  python agent/post.py publish   # publish out/next.json to Instagram, append to posted_log.json
Set DRY_RUN=1 to skip real publishing.
"""
import csv, io, json, os, random, re, sys, time, datetime
import requests
from cards import make_card

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "posted_log.json")
NEXT = os.path.join(ROOT, "out", "next.json")
GRAPH = "https://graph.facebook.com/v21.0"

BRAND = os.environ.get("BRAND_NAME", "Flame and Fondue")
TAGLINE = os.environ.get("TAGLINE", "Warmth you can taste")
SITE = os.environ.get("SITE_URL", "https://flameandfondue.web.app")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
CORE_TAGS = ["#flameandfondue", "#gourmetcandles", "#candlesofinstagram", "#homefragrance", "#giftideas"]

ANGLES = [
    "product spotlight: describe the mood and scent experience",
    "gifting: why this candle makes a thoughtful gift, mention the Gifting Note option",
    "cozy evening ritual: a short relatable scene featuring this candle",
    "pack of 6 / variety: invite people to try several scents (only if relevant, otherwise spotlight)",
    "pre-order nudge: warm, low-pressure call to pre-order on WhatsApp",
]


def load_log():
    return json.load(open(LOG)) if os.path.exists(LOG) else []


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
        if active in ("false", "no", "0", "hidden"):
            continue
        price = pick(row, "price", "price_inr", "mrp")
        if price and re.fullmatch(r"[\d,.]+", price):
            price = "₹" + price
        items.append({
            "sku": pick(row, "sku", "id") or name,
            "name": name,
            "price": price,
            "desc": pick(row, "description", "notes", "scent", "tagline"),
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


def write_caption(p, angle):
    prompt = f"""You write Instagram posts for {BRAND}, a gourmet candle brand. Tagline: "{TAGLINE}". Site: {SITE}.
Product: {p['name']} {('- ' + p['price']) if p['price'] else ''} {('- ' + p['desc']) if p['desc'] else ''}
Angle: {angle}

Rules: warm, sensory, concise (40-80 words), 1-2 emojis max. Orders are pre-orders via WhatsApp; end with a call to action pointing to the link in bio.
Never state stock counts, never invent discounts or health claims, only use the price given.
Return ONLY JSON: {{"caption": "...", "hashtags": ["#tag", ... 10 to 12 relevant tags, mix broad and niche, no spaces in tags]}}"""
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": MODEL, "max_tokens": 700, "messages": [{"role": "user", "content": prompt}]},
        timeout=60,
    )
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json()["content"])
    data = json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip())
    tags = []
    for t in CORE_TAGS + data.get("hashtags", []):
        t = "#" + re.sub(r"[^\w]", "", t.lstrip("#"))
        if len(t) > 1 and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    return data["caption"].strip(), tags[:20]


def prepare():
    log = load_log()
    p = choose(load_catalog(), log)
    angle = ANGLES[len(log) % len(ANGLES)]
    caption, tags = write_caption(p, angle)
    today = datetime.date.today().isoformat()
    fname = f"{today}-{len(log)+1:04d}.jpg"
    make_card(os.path.join(ROOT, "images", fname), p["name"], p["price"], TAGLINE, dark=(len(log) % 2 == 1))
    repo = os.environ.get("GITHUB_REPOSITORY", "OWNER/REPO")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    os.makedirs(os.path.dirname(NEXT), exist_ok=True)
    json.dump({
        "sku": p["sku"], "name": p["name"], "date": today,
        "image_url": f"https://raw.githubusercontent.com/{repo}/{branch}/images/{fname}",
        "caption": caption + "\n\n.\n.\n" + " ".join(tags),
    }, open(NEXT, "w"), ensure_ascii=False, indent=2)
    print(open(NEXT).read())


def graph(method, path, **params):
    params["access_token"] = os.environ["IG_ACCESS_TOKEN"]
    r = requests.request(method, f"{GRAPH}/{path}", data=params if method == "POST" else None,
                         params=params if method == "GET" else None, timeout=60)
    if not r.ok:
        sys.exit(f"Instagram API error {r.status_code}: {r.text}")
    return r.json()


def publish():
    post = json.load(open(NEXT))
    if os.environ.get("DRY_RUN") == "1":
        print("DRY RUN - not publishing."); return
    ig = os.environ["IG_USER_ID"]
    # raw.githubusercontent can lag a few seconds after a push
    for _ in range(6):
        if requests.head(post["image_url"], timeout=20).ok:
            break
        time.sleep(10)
    c = graph("POST", f"{ig}/media", image_url=post["image_url"], caption=post["caption"])["id"]
    for _ in range(12):
        status = graph("GET", c, fields="status_code").get("status_code")
        if status == "FINISHED":
            break
        if status == "ERROR":
            sys.exit("Media container failed processing.")
        time.sleep(5)
    media_id = graph("POST", f"{ig}/media_publish", creation_id=c)["id"]
    log = load_log()
    log.append({"sku": post["sku"], "date": post["date"], "media_id": media_id,
                "posted_at": datetime.datetime.utcnow().isoformat() + "Z"})
    json.dump(log, open(LOG, "w"), indent=2)
    print("Published:", media_id)


if __name__ == "__main__":
    {"prepare": prepare, "publish": publish}[sys.argv[1]]()
