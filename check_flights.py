"""
Multi-Airline Flight Price Alert: Manila (MNL) to Davao (DVO)
Monitors Cebu Pacific, AirAsia, and Philippine Airlines for promo fares.
Sends a Gmail alert when any price drops below the configured threshold.
"""

import os
import re
import smtplib
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# --- Configuration (set these as GitHub Secrets) ---
GMAIL_USER         = os.environ.get("GMAIL_USER", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
ALERT_EMAIL        = os.environ.get("ALERT_EMAIL", "")
PRICE_THRESHOLD    = int(os.environ.get("PRICE_THRESHOLD", "2000"))

ORIGIN      = "MNL"
DESTINATION = "DVO"
DAYS_AHEAD  = 90  # Check next 90 days to catch more promos

# Airline configs
AIRLINES = {
    "Cebu Pacific": {
        "color": "#ff6900",
        "promo_url": "https://www.cebupacificair.com/en-ph/seat-sale",
        "book_url": "https://www.cebupacificair.com/en-ph/flights?origin=MNL&destination=DVO&departureDate={date}&tripType=O&adult=1&child=0&infant=0",
    },
    "AirAsia": {
        "color": "#e21b23",
        "promo_url": "https://www.airasia.com/en/ph/promotions",
        "book_url": "https://www.airasia.com/en/ph/flights/search?origin=MNL&destination=DVO&departureDate={date}&cabinClass=Economy&adult=1&child=0&infant=0",
    },
    "Philippine Airlines": {
        "color": "#003087",
        "promo_url": "https://www.philippineairlines.com/en/ph/home/deals-and-offers",
        "book_url": "https://book.philippineairlines.com/booking?origin=MNL&destination=DVO&departureDate={date}&adult=1&child=0&infant=0",
    },
}


def make_browser_context(playwright):
    """Create a headless Chromium browser context that looks like a real user."""
    browser = playwright.chromium.launch(
        headless=True,
        args=[
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
        ]
    )
    context = browser.new_context(
        user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        viewport={"width": 1280, "height": 800},
        locale="en-PH",
    )
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )
    return browser, context


def extract_prices(content: str) -> list:
    """Extract all PHP prices from raw HTML content."""
    prices = []
    patterns = [
        r'PHP\s*([\d,]+)',
        r'₱\s*([\d,]+)',
        r'"price":\s*([\d.]+)',
        r'"amount":\s*([\d.]+)',
        r'"fare":\s*([\d.]+)',
        r'data-price="([\d.]+)"',
    ]
    for pattern in patterns:
        for match in re.findall(pattern, content):
            try:
                price = float(str(match).replace(",", ""))
                if 500 <= price <= 20000:
                    prices.append(price)
            except ValueError:
                continue
    return prices


def dismiss_popups(page):
    """Try to close cookie/consent popups."""
    try:
        btn = page.locator(
            "button:has-text('Accept'), button:has-text('OK'), "
            "button:has-text('Got it'), button:has-text('Close'), "
            "button:has-text('No thanks')"
        )
        if btn.count() > 0:
            btn.first.click()
            page.wait_for_timeout(1000)
    except Exception:
        pass


# ---------- Cebu Pacific ----------

def scrape_cebu_pacific(page, dates: list) -> tuple:
    cheapest, best_date = None, None
    for date_str in dates:
        url = (
            f"https://www.cebupacificair.com/en-ph/flights"
            f"?origin=MNL&destination=DVO&departureDate={date_str}"
            f"&tripType=O&adult=1&child=0&infant=0"
        )
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            dismiss_popups(page)
            page.wait_for_timeout(3000)
            prices = extract_prices(page.content())
            if prices:
                day_min = min(prices)
                print(f"    CEB {date_str}: PHP {day_min:,.0f}")
                if cheapest is None or day_min < cheapest:
                    cheapest, best_date = day_min, date_str
        except Exception as e:
            print(f"    CEB {date_str} error: {e}")
    return cheapest, best_date


# ---------- AirAsia ----------

def scrape_airasia(page, dates: list) -> tuple:
    cheapest, best_date = None, None
    for date_str in dates:
        url = (
            f"https://www.airasia.com/en/ph/flights/search"
            f"?origin=MNL&destination=DVO&departureDate={date_str}"
            f"&cabinClass=Economy&adult=1&child=0&infant=0"
        )
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            dismiss_popups(page)
            page.wait_for_timeout(4000)

            # AirAsia loads prices dynamically; wait for price elements
            try:
                page.wait_for_selector("[class*='price'], [class*='fare'], [class*='amount']", timeout=10000)
            except PlaywrightTimeout:
                pass

            prices = extract_prices(page.content())

            # Also try JS extraction
            try:
                js_prices = page.evaluate("""
                    () => {
                        const els = document.querySelectorAll('[class*="price"],[class*="fare"],[class*="amount"]');
                        const found = [];
                        els.forEach(el => {
                            const t = el.innerText || '';
                            const m = t.match(/[0-9,]+/);
                            if (m) {
                                const v = parseFloat(m[0].replace(/,/g,''));
                                if (v >= 500 && v <= 20000) found.push(v);
                            }
                        });
                        return found;
                    }
                """)
                prices.extend(js_prices)
            except Exception:
                pass

            if prices:
                day_min = min(prices)
                print(f"    AA  {date_str}: PHP {day_min:,.0f}")
                if cheapest is None or day_min < cheapest:
                    cheapest, best_date = day_min, date_str
        except Exception as e:
            print(f"    AA  {date_str} error: {e}")
    return cheapest, best_date


# ---------- Philippine Airlines ----------

def scrape_pal(page, dates: list) -> tuple:
    cheapest, best_date = None, None
    for date_str in dates:
        # PAL uses DD-MMM-YYYY format
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        pal_date = dt.strftime("%d-%b-%Y").upper()
        url = (
            f"https://book.philippineairlines.com/booking"
            f"?origin=MNL&destination=DVO&departureDate={pal_date}"
            f"&adult=1&child=0&infant=0&tripType=O"
        )
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            dismiss_popups(page)
            page.wait_for_timeout(4000)
            prices = extract_prices(page.content())
            if prices:
                day_min = min(prices)
                print(f"    PAL {date_str}: PHP {day_min:,.0f}")
                if cheapest is None or day_min < cheapest:
                    cheapest, best_date = day_min, date_str
        except Exception as e:
            print(f"    PAL {date_str} error: {e}")
    return cheapest, best_date


# ---------- Email ----------

def send_alert_email(results: list):
    """
    Send a combined email alert listing all airlines with prices below threshold.
    results = [{"airline": "...", "price": 1500, "date": "2026-07-15", "color": "#ff6900", "book_url": "..."}, ...]
    """
    if not all([GMAIL_USER, GMAIL_APP_PASSWORD, ALERT_EMAIL]):
        raise ValueError("Email credentials are missing from GitHub Secrets.")

    airlines_text = ", ".join([r["airline"] for r in results])
    subject = f"Flight Alert: MNL to DVO below PHP {PRICE_THRESHOLD:,} on {airlines_text}!"

    cards_html = ""
    for r in results:
        book_url = r["book_url"].format(date=r["date"])
        cards_html += f"""
        <div style="background: white; border-radius: 8px; padding: 20px;
                    margin-bottom: 15px; border-left: 5px solid {r['color']};">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <div>
                    <p style="margin: 0; font-size: 13px; color: #666;">{r['airline']}</p>
                    <p style="margin: 5px 0; font-size: 36px; font-weight: bold; color: {r['color']};">
                        PHP {r['price']:,.0f}
                    </p>
                    <p style="margin: 0; font-size: 13px; color: #444;">
                        Travel date: <strong>{r['date']}</strong>
                    </p>
                </div>
                <a href="{book_url}"
                   style="background: {r['color']}; color: white; padding: 10px 18px;
                          border-radius: 6px; text-decoration: none; font-weight: bold;
                          font-size: 14px; white-space: nowrap;">
                    Book Now
                </a>
            </div>
        </div>
        """

    html_body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 620px; margin: 0 auto; padding: 20px;">
        <div style="background: linear-gradient(135deg, #1a73e8, #0d47a1);
                    color: white; padding: 25px; border-radius: 8px 8px 0 0;">
            <h2 style="margin: 0; font-size: 22px;">MNL to DVO Price Alert</h2>
            <p style="margin: 6px 0 0 0; opacity: 0.85; font-size: 14px;">
                {len(results)} airline(s) found below PHP {PRICE_THRESHOLD:,}
            </p>
        </div>

        <div style="background: #f8f9fa; padding: 20px;
                    border: 1px solid #e0e0e0; border-top: none; border-radius: 0 0 8px 8px;">

            <p style="color: #555; font-size: 14px; margin: 0 0 15px 0;">
                The following airlines have fares below your PHP {PRICE_THRESHOLD:,} threshold:
            </p>

            {cards_html}

            <p style="color: #e53935; font-size: 13px; text-align: center; margin-top: 10px;">
                Promo prices change fast. Book immediately before they sell out!
            </p>
        </div>

        <div style="padding: 15px; text-align: center; color: #bbb; font-size: 11px;">
            Sent automatically by your Flight Price Monitor via GitHub Actions.
            Checked at {datetime.utcnow().strftime("%B %d, %Y %H:%M UTC")} (PHT: +8hrs)
        </div>
    </body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = GMAIL_USER
    msg["To"]      = ALERT_EMAIL
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(GMAIL_USER, GMAIL_APP_PASSWORD)
        server.sendmail(GMAIL_USER, ALERT_EMAIL, msg.as_string())

    print(f"Alert email sent to {ALERT_EMAIL}")


# ---------- Main ----------

def main():
    print("=" * 60)
    print(f"Multi-Airline Price Monitor | {ORIGIN} to {DESTINATION}")
    print(f"Airlines: Cebu Pacific, AirAsia, Philippine Airlines")
    print(f"Threshold: PHP {PRICE_THRESHOLD:,} | Checking next {DAYS_AHEAD} days")
    print(f"Run time: {datetime.utcnow().isoformat()} UTC")
    print("=" * 60)

    # Sample every 3rd day to keep runtime reasonable
    all_dates = [
        (datetime.now() + timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(1, DAYS_AHEAD + 1)
    ]
    sample_dates = all_dates[::3][:15]  # max 15 date checks per airline

    alerts = []

    with sync_playwright() as p:
        browser, context = make_browser_context(p)
        page = context.new_page()

        # --- Cebu Pacific ---
        print(f"\n[1/3] Checking Cebu Pacific...")
        try:
            price, date = scrape_cebu_pacific(page, sample_dates)
            if price is not None:
                print(f"  Cheapest: PHP {price:,.0f} on {date}")
                if price < PRICE_THRESHOLD:
                    alerts.append({
                        "airline": "Cebu Pacific",
                        "price": price,
                        "date": date,
                        "color": AIRLINES["Cebu Pacific"]["color"],
                        "book_url": AIRLINES["Cebu Pacific"]["book_url"],
                    })
            else:
                print("  No prices found.")
        except Exception as e:
            print(f"  Cebu Pacific check failed: {e}")

        # --- AirAsia ---
        print(f"\n[2/3] Checking AirAsia...")
        try:
            price, date = scrape_airasia(page, sample_dates)
            if price is not None:
                print(f"  Cheapest: PHP {price:,.0f} on {date}")
                if price < PRICE_THRESHOLD:
                    alerts.append({
                        "airline": "AirAsia",
                        "price": price,
                        "date": date,
                        "color": AIRLINES["AirAsia"]["color"],
                        "book_url": AIRLINES["AirAsia"]["book_url"],
                    })
            else:
                print("  No prices found.")
        except Exception as e:
            print(f"  AirAsia check failed: {e}")

        # --- Philippine Airlines ---
        print(f"\n[3/3] Checking Philippine Airlines...")
        try:
            price, date = scrape_pal(page, sample_dates)
            if price is not None:
                print(f"  Cheapest: PHP {price:,.0f} on {date}")
                if price < PRICE_THRESHOLD:
                    alerts.append({
                        "airline": "Philippine Airlines",
                        "price": price,
                        "date": date,
                        "color": AIRLINES["Philippine Airlines"]["color"],
                        "book_url": AIRLINES["Philippine Airlines"]["book_url"],
                    })
            else:
                print("  No prices found.")
        except Exception as e:
            print(f"  PAL check failed: {e}")

        browser.close()

    # --- Results ---
    print("\n" + "=" * 60)
    if alerts:
        print(f"ALERT: {len(alerts)} airline(s) below PHP {PRICE_THRESHOLD:,}! Sending email...")
        send_alert_email(alerts)
    else:
        print(f"No airlines found below PHP {PRICE_THRESHOLD:,}. No alert sent.")

    print("Done.")


if __name__ == "__main__":
    main()