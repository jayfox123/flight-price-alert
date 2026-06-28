# Cebu Pacific Flight Price Alert: Manila to Davao

Automatically monitors Cebu Pacific's website for MNL to DVO flight prices,
including flash sales and seat sale promos. Sends a Gmail alert when any price
drops below PHP 2,000. Runs free on GitHub Actions every 4 hours.

---

## How It Works

1. GitHub Actions triggers the script every 4 hours
2. A headless browser (Playwright + Chromium) opens Cebu Pacific's website
   just like a real user would
3. It checks flights across the next 30 days and finds the cheapest price
4. It also checks Cebu Pacific's Seat Sale promo page for active deals
5. If any price is below your threshold, you get an email immediately

---

## Why a Headless Browser?

Cebu Pacific blocks simple scripts. Using Playwright makes the checker look
like a real Chrome browser visiting the site, which is the only reliable way
to catch promo fares and flash sales that third-party APIs miss.

---

## Setup Guide

### Step 1: Put Files in Your GitHub Repo

Upload these files to your `flight-price-alert` GitHub repository:
- `check_flights.py`
- `.github/workflows/flight-monitor.yml`
- `README.md`

If you already have the old files, just replace them with these new ones.

---

### Step 2: Set Up Gmail App Password

If you haven't done this yet:
1. Go to myaccount.google.com
2. Search for "App passwords" in the search bar
3. Create one for "Mail" and copy the 16-character password

---

### Step 3: Add GitHub Secrets

Go to your repo: **Settings > Secrets and variables > Actions > New repository secret**

You only need 4 secrets now (no API key needed!):

| Secret Name | Value |
|---|---|
| `GMAIL_USER` | Your Gmail address (e.g. yourname@gmail.com) |
| `GMAIL_APP_PASSWORD` | The 16-character App Password from Step 2 |
| `ALERT_EMAIL` | Where to receive alerts (can be same Gmail) |
| `PRICE_THRESHOLD` | `2000` |

---

### Step 4: Test It

1. Go to the **Actions** tab in your GitHub repo
2. Click **"Cebu Pacific Price Monitor"** in the left sidebar
3. Click **"Run workflow"** to test it right now
4. Click on the running job to watch the logs live

---

## Changing How Often It Runs

Edit `.github/workflows/flight-monitor.yml`. The default is every 4 hours.

```yaml
# Every 4 hours (default)
- cron: "0 */4 * * *"

# Every 2 hours (more frequent)
- cron: "0 */2 * * *"

# Every hour (maximum)
- cron: "0 * * * *"
```

Note: GitHub Actions free tier gives you 2,000 minutes/month.
Every 4 hours uses about 150 minutes/month (well within the free limit).

---

## What the Email Looks Like

When a price below PHP 2,000 is found, you receive:
- The exact price and travel date found
- A direct "Book Now" link to Cebu Pacific for that date
- A banner if an active Seat Sale was also detected
- The exact time the alert was triggered

---

## File Structure

```
flight-price-alert/
├── .github/
│   └── workflows/
│       └── flight-monitor.yml   # GitHub Actions schedule
├── check_flights.py             # Main price checker script
└── README.md                    # This file
```
