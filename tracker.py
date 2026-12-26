import os
import re
import json
import smtplib
import requests
import pandas as pd
from io import StringIO
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timezone, timedelta

# 1. YOUR CUSTOM INVESTOR LIST (Case-insensitive partial matching)
INVESTORS = [
    "Radhakishan S Damani", "Radhakishan Damani",
    "Gopikishan S Damani", "Gopikishan Damani",
    "Kirandevi Damani", "Shrikantadevi Damani",
    "Bright Star Investments", "Derive Trading",
    "Bottle Palm Trust", "Gulmohar Trust", "Karnikar Trust", "Mountain Glory Trust",
    "Ashish Kacholia", "Suryavanshi Commotrade", "Bengal Finance",
    "Madhusudan Murlidhar Kela", "Madhusudan Kela", "Madhuri Madhusudan Kela", "Madhuri Kela",
    "Cohesion MK", "MK Ventures", "MKVentures", "Invexa Capital",
    "Akash Bhanshali", "Akash Manek Bhanshali", "Vallabh Roopchand Bhanshali", "Vallabh Bhanshali", "Enam Holdings",
    "Mukul Agrawal", "Mukul Mahavir Agrawal", "Mukul Mahavir Prasad",
    "Param Capital",
    "Vijay Kishanlal Kedia", "Vijay Kedia", "Ankit Vijay Kedia", "Ankit Kedia",
    "Manju Kedia", "Pratik Kedia", "Kedia Securities",
    "Dolly Khanna", "Rajiv Khanna"
]

MIN_QUANTITY = 99999  # Strictly above 99,999 (i.e. >= 100,000)
SEEN_FILE = "seen_deals.json"

GMAIL_USER = os.getenv("GMAIL_USER")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_seen(seen_set):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen_set), f, indent=2)

def clean_number(val):
    if pd.isna(val):
        return 0
    cleaned = re.sub(r"[^\d.]", "", str(val))
    try:
        return float(cleaned)
    except ValueError:
        return 0

def fetch_deals():
    # Attempt 1: Tickertape Market Movers (Next.js data / HTML tables)
    try:
        resp = requests.get("https://tickertape.in", headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            tables = pd.read_html(StringIO(resp.text))
            for t in tables:
                cols = [str(c).lower() for c in t.columns]
                if any("client" in c or "party" in c or "investor" in c for c in cols):
                    return t, "Tickertape"
    except Exception as e:
        print(f"Tickertape HTML check skipped: {e}")

    # Attempt 2: ScanX (Aggregates exact same NSE & BSE bulk/block deals without login walls)
    try:
        resp = requests.get("https://scanx.trade", headers=HEADERS, timeout=15)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))
        if tables:
            df = pd.concat(tables, ignore_index=True)
            return df, "ScanX (NSE/BSE Mirror)"
    except Exception as e:
        print(f"ScanX fetch failed: {e}")

    return pd.DataFrame(), "None"

def send_email(matches, source):
    if not GMAIL_USER or not GMAIL_APP_PASSWORD:
        print("Gmail credentials not set. Matches found:\n", matches)
        return

    ist = timezone(timedelta(hours=5, minutes=30))
    now_ist = datetime.now(ist).strftime("%d %b %Y, %I:%M %p IST")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"🚨 Superstar Bulk BUY Alert ({len(matches)} New Trade{'s' if len(matches) > 1 else ''})"
    msg["From"] = GMAIL_USER
    msg["To"] = GMAIL_USER

    rows_html = ""
    for m in matches:
        rows_html += f"""
        <tr>
            <td style="padding:8px; border:1px solid #ddd;"><b>{m['stock']}</b></td>
            <td style="padding:8px; border:1px solid #ddd; color:green;"><b>{m['action']}</b></td>
            <td style="padding:8px; border:1px solid #ddd;">{m['client']}</td>
            <td style="padding:8px; border:1px solid #ddd;">{m['qty']:,.0f}</td>
            <td style="padding:8px; border:1px solid #ddd;">₹{m['price']}</td>
        </tr>
        """

    html = f"""
    <html>
      <body style="font-family: Arial, sans-serif;">
        <h3>New Superstar Investor Bulk BUY Alert</h3>
        <p>Checked via <b>{source}</b> at {now_ist}</p>
        <table style="border-collapse: collapse; width: 100%;">
          <tr style="background-color: #f2f2f2;">
            <th style="padding:8px; border:1px solid #ddd; text-align:left;">Stock</th>
            <th style="padding:8px; border:1px solid #ddd; text-align:left;">Type</th>
            <th style="padding:8px; border:1px solid #ddd; text-align:left;">Investor / Entity</th>
            <th style="padding:8px; border:1px solid #ddd; text-align:left;">Quantity</th>
            <th style="padding:8px; border:1px solid #ddd; text-align:left;">Avg Price</th>
          </tr>
          {rows_html}
        </table>
      </body>
    </html>
    """

    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP_SSL("gmail.com", 465) as server:
        server.login(GMAIL_USER, GMAIL_APP_PASSWORD)
        server.sendmail(GMAIL_USER, GMAIL_USER, msg.as_string())
    print(f"Email sent successfully for {len(matches)} match(es)!")

def main():
    df, source = fetch_deals()
    if df.empty:
        print("No deal tables fetched.")
        return

    df.columns = [str(c).strip() for c in df.columns]

    # Identify column names dynamically
    col_stock = next((c for c in df.columns if any(k in c.lower() for k in ["stock", "symbol", "company", "security"])), None)
    col_client = next((c for c in df.columns if any(k in c.lower() for k in ["client", "party", "investor", "name"])), None)
    col_action = next((c for c in df.columns if any(k in c.lower() for k in ["action", "buy", "type", "deal", "side"])), None)
    col_qty = next((c for c in df.columns if any(k in c.lower() for k in ["qty", "quantity", "shares"])), None)
    col_price = next((c for c in df.columns if any(k in c.lower() for k in ["price", "avg", "rate"])), None)

    if not all([col_stock, col_client, col_action, col_qty]):
        print(f"Missing expected columns. Found: {df.columns.tolist()}")
        return

    seen = load_seen()
    ist_today = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
    new_matches = []

    pattern = "|".join(re.escape(inv) for inv in INVESTORS)

    for _, row in df.iterrows():
        client = str(row[col_client]).strip()
        action = str(row[col_action]).strip().upper()
        stock = str(row[col_stock]).strip()
        qty = clean_number(row[col_qty])
        price = str(row[col_price]).strip() if col_price else "N/A"

        # Filter 1: Must be a BUY
        if "BUY" not in action and "PURCHASE" not in action:
            continue

        # Filter 2: Quantity strictly above 99,999
        if qty <= MIN_QUANTITY:
            continue

        # Filter 3: Investor name match
        if not re.search(pattern, client, flags=re.IGNORECASE):
            continue

        # Create a unique fingerprint so you never get duplicate emails for the same deal
        deal_id = f"{ist_today}|{stock}|{client}|{int(qty)}|{price}"
        if deal_id in seen:
            continue

        seen.add(deal_id)
        new_matches.append({
            "stock": stock,
            "action": "BUY",
            "client": client,
            "qty": qty,
            "price": price
        })

    if new_matches:
        send_email(new_matches, source)
        save_seen(seen)
    else:
        print(f"Checked {len(df)} deals via {source}. No new matching BUY deals > 99,999.")

if __name__ == "__main__":
    main()
