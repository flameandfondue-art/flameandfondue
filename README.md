# Flame and Fondue - Instagram agent

Posts twice daily (12:30 PM and 7:30 PM IST). Each run picks the least-recently-posted product from your
catalog CSV, has Claude write a caption + hashtags, renders a branded 1080x1080 card, and publishes it
through the official Instagram Graph API.

## Setup
1. Create a **public** GitHub repo and upload this folder's contents (Instagram needs public image URLs).
2. Repo > Settings > Secrets and variables > Actions > add:
   - `CATALOG_CSV_URL` - your published Google Sheets CSV link (needs columns like name, price, sku)
   - `ANTHROPIC_API_KEY` - from console.anthropic.com
   - `IG_USER_ID` - your Instagram Business Account ID
   - `IG_ACCESS_TOKEN` - Page access token with instagram_basic, instagram_content_publish, pages_show_list
3. Actions tab > "Instagram posts" > Run workflow with dry_run = true. Check the logs for the caption.
4. Run again with dry_run = false for one real post. After that the schedule takes over.

## Getting the token and ID
1. developers.facebook.com > Create app (Business) > add Instagram Graph API.
2. Graph API Explorer: select your app, add the three permissions, generate a user token, then exchange it
   for a long-lived token (GET /oauth/access_token?grant_type=fb_exchange_token&client_id=APP_ID&client_secret=APP_SECRET&fb_exchange_token=TOKEN).
3. GET /me/accounts with the long-lived token: the `access_token` for your Page there is a Page token that does not expire. Use it as `IG_ACCESS_TOKEN`.
4. GET /PAGE_ID?fields=instagram_business_account gives your `IG_USER_ID`.

Note: while your Meta app is in Development mode it works for your own account. No app review is needed for that.

## Tweaks
Edit `ANGLES`, `CORE_TAGS` and post times (cron lines, in UTC) as you like. GitHub cron can run a few minutes late.
