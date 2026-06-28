"""
Cebu Pacific Flight Price Alert: Manila (MNL) to Davao (DVO)
Uses a headless browser (Playwright) to scrape real prices including promos/seat sales.
Sends a Gmail alert when price drops below the configured threshold.
"""

import os
import re
import smtplib
import json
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

# Check flights for the next N days and pick the cheapest
DAYS_AHEAD = 30


def build_search_url(date_str: str) -> str:
    """Build Cebu Pacific booking search URL for a given date (YYYY-MM-DD)."""
    return (
        f"https://www.cebupacificair.com/en-ph/flights"
        f"?origin={ORIGIN}&destination={DESTINATION}"
        f"&departureDate={date_str}&tripType=O&adult=1&child=0&infant=0"
    )


def extract_prices_from_page(page) -> list[float]:
    """
    Extract all visible prices from the Cebu Pacific search results page.
    Looks for PHP amounts in the format '1,299' or '1299'.
    """
    prices = []

    try:
        # Wait for flight results to load
        page.wait_for_selector("text=PHP", timeout=20000)
    except PlaywrightTimeout:
        print("  Timed out waiting for prices to load on this date.")
        return prices

    # Get all text content on the page
    content = page.content()

    # Find all PHP price patterns: PHP 1,299 or PHP1299 or ₱1,299
    patterns = [
        r'PHP\s*[\s]*([\d,]+)',
        r'₱\s*([\d,]+)',
        r'"price":\s*([\d.]+)',
        r'"amount":\s*([\d.]+)',
        r'data-price="([\d.]+)"',
    ]

    for pattern in patterns:
        matches = re.findall(pattern, content)
        for match in matches:
            try:
                price = float(str(match).replace(",", ""))
                # Filter to realistic flight price range (PHP 500 to PHP 20,000)
                if 500 <= price <= 20000:
                    prices.append(price)
            except ValueError:
                continue

    # Also try to get prices via page evaluation (JavaScript)
    try:
        js_prices = page.evaluate("""
            () => {
                const priceElements = document.querySelectorAll(
                    '[class*="price"], [class*="fare"], [class*="amount"], [data-price]'
                );
                const found = [];
                priceElements.forEach(el => {
                    const text = el.innerText || el.getAttribute('data-price') || '';
                    const match = text.match(/[\d,]+/);
                    if (match) {
                        const val = parseFloat(match[0].replace(/,/g, ''));
                        if (val >= 500 && val <= 20000) found.push(val);
                    }
                });
                return found;
            }
        """)
        prices.extend(js_prices)
    except Exception:
        pass

    return prices


def scrape_cebu_pacific() -> tuple[float | None, str | None]:
    """
    Scrape Cebu Pacific for the cheapest MNL-DVO price across the next DAYS_AHEAD days.
    Returns (cheapest_price, best_date) or (None, None) if not found.
    """
    cheapest_price = None
    best_date = None

    dates_to_check = [
        (datetime.now() + timedelta(days=i)).strftime("%Y-%m-%d")
        for i in range(1, DAYS_AHEAD + 1)
    ]

    with sync_playwright() as p:
        browser = p.chromium.launch(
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

        # Mask automation signals
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        """)

        page = context.new_page()

        # Check a sample of dates (every 3rd day to avoid too many requests)
        sample_dates = dates_to_check[::3][:10]

        for date_str in sample_dates:
            url = build_search_url(date_str)
            print(f"  Checking {date_str}...")

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)

                # Handle cookie/consent popups if they appear
                try:
                    accept_btn = page.locator("button:has-text('Accept'), button:has-text('OK'), button:has-text('Got it')")
                    if accept_btn.count() > 0:
                        accept_btn.first.click()
                        page.wait_for_timeout(1000)
                except Exception:
                    pass

                # Wait a moment for dynamic content
                page.wait_for_timeout(3000)

                prices = extract_prices_from_page(page)

                if prices:
                    day_cheapest = min(prices)
                    print(f"    Found prices: {sorted(set(prices))[:5]} | Cheapest: PHP {day_cheapest:,.0f}")

                    if cheapest_price is None or day_cheapest < cheapest_price:
                        cheapest_price = day_cheapest
                        best_date = date_str
                else:
                    print(f"    No prices found for this date.")

            except Exception as e:
                print(f"    Error checking {date_str}: {e}")
                continue

        browser.close()

    return cheapest_price, best_date


def check_promo_page() -> list[dict]:
    """
    Also check Cebu Pacific's seat sale / promo page for any active deals.
    Returns a list of promo dicts with name and details.
    """
    promos = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()

        try:
            page.goto("https://www.cebupacificair.com/en-ph/seat-sale", timeout=30000)
            page.wait_for_timeout(3000)

            # Look for promo/sale items
            content = page.inner_text("body")

            # Check if MNL or DVO or Davao appears in promos
            if any(kw in content for kw in ["MNL", "DVO", "Manila", "Davao", "Seat Sale", "PISO"]):
                promos.append({
                    "found": True,
                    "note": "Active promotions detected on Cebu Pacific seat sale page!"
                })

        except Exception as e:
            print(f"  Could not load promo page: {e}")
        finally:
            browser.close()

    return promos


def send_alert_email(price: float, date: str, promos: list):
    """Send a Gmail alert when a price below threshold is found."""
    if not all([GMAIL_USER, GMAIL_APP_PASSWORD, ALERT_EMAIL]):
        raise ValueError("Email credentials are not fully set in GitHub Secrets.")

    promo_banner = ""
    if promos:
        promo_banner = """
        <div style="background: #ff6900; color: white; padding: 12px 20px;
                    border-radius: 6px; margin-bottom: 15px; font-weight: bold;">
            Active Seat Sale detected on Cebu Pacific! This may be a promo fare.
        </div>
        """

    subject = f"Flight Alert: MNL to DVO at PHP {price:,.0f} on {date}!"

    html_body = f"""
    <html>
    <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">

        <div style="background: #ff6900; color: white; padding: 20px; border-radius: 8px 8px 0 0;">
        <h2 style="margin: 0;">Cebu Pacific Price Alert</h2>
        <p style="margin: 5px 0 0 0; opacity: 0.9;">Manila (MNL) to Davao (DVO)</p>
        </div>

        <div style="background: #f8f9fa; padding: 20px; border: 1px solid #e0e0e0; border-top: none;">

        {promo_banner}

        <div style="background: white; border-radius: 8px; padding: 20px;
                    text-align: center; margin-bottom: 20px; border: 2px solid #ff6900;">
            <p style="color: #666; margin: 0 0 5px 0; font-size: 14px;">Lowest Price Found</p>
            <p style="color: #ff6900; font-size: 52px; font-weight: bold; margin: 0;">
            PHP {price:,.0f}
            </p>
            <p style="color: #34a853; margin: 5px 0 0 0;">
            Below your threshold of PHP {PRICE_THRESHOLD:,}!
            </p>
        </div>

        <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px;">
            <tr>
            <td style="padding: 10px; color: #666; font-size: 14px; border-bottom: 1px solid #eee;">Route</td>
            <td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #eee;">
                Manila (MNL) to Davao (DVO)
            </td>
            </tr>
            <tr>
            <td style="padding: 10px; color: #666; font-size: 14px; border-bottom: 1px solid #eee;">Travel Date</td>
            <td style="padding: 10px; font-weight: bold; border-bottom: 1px solid #eee;">{date}</td>
            </tr>
            <tr>
            <td style="padding: 10px; color: #666; font-size: 14px; border-bottom: 1px solid #eee;">Alert Sent</td>
            <td style="padding: 10px; border-bottom: 1px solid #eee;">
                {datetime.utcnow().strftime("%B %d, %Y at %H:%M UTC")}
            </td>
            </tr>
            <tr>
            <td style="padding: 10px; color: #666; font-size: 14px;">Your Threshold</td>
            <td style="padding: 10px;">PHP {PRICE_THRESHOLD:,}</td>
            </tr>
        </table>

        <div style="text-align: center; margin-bottom: 15px;">
            <a href="https://www.cebupacificair.com/en-ph/flights?origin=MNL&destination=DVO&departureDate={date}&tripType=O&adult=1&child=0&infant=0"
            style="background: #ff6900; color: white; padding: 14px 28px; border-radius: 6px;
                    text-decoration: none; font-weight: bold; display: inline-block; font-size: 16px;">
            Book Now on Cebu Pacific
            </a>
        </div>

        <p style="color: #999; font-size: 12px; text-align: center;">
            Prices change fast. Book immediately before the promo ends!
        </p>
        </div>

        <div style="padding: 15px; text-align: center; color: #bbb; font-size: 11px;">
        Sent automatically by your Flight Price Monitor via GitHub Actions.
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


def main():
    print("=" * 55)
    print(f"Cebu Pacific Price Monitor | {ORIGIN} to {DESTINATION}")
    print(f"Threshold: PHP {PRICE_THRESHOLD:,} | Checking next {DAYS_AHEAD} days")
    print(f"Run time: {datetime.utcnow().isoformat()} UTC")
    print("=" * 55)

    # Step 1: Check promo page for active seat sales
    print("\n[1/2] Checking Cebu Pacific promo/seat sale page...")
    try:
        promos = check_promo_page()
        if promos:
            print(f"  Promos found: {len(promos)}")
        else:
            print("  No active promos detected on promo page.")
    except Exception as e:
        print(f"  Promo page check failed: {e}")
        promos = []

    # Step 2: Scrape actual flight prices
    print(f"\n[2/2] Scraping flight prices...")
    try:
        cheapest, best_date = scrape_cebu_pacific()
    except Exception as e:
        print(f"  Scraping failed: {e}")
        return

    print("\n" + "-" * 55)

    if cheapest is None:
        print("No prices found. Cebu Pacific may have changed their page structure.")
        print("No alert sent.")
        return

    print(f"Cheapest price found: PHP {cheapest:,.0f} on {best_date}")

    if cheapest < PRICE_THRESHOLD:
        print(f"BELOW threshold of PHP {PRICE_THRESHOLD:,}! Sending email alert...")
        send_alert_email(cheapest, best_date, promos)
    else:
        print(f"Price is above threshold (PHP {PRICE_THRESHOLD:,}). No alert sent.")

    print("Done.")


if __name__ == "__main__":
    main()
