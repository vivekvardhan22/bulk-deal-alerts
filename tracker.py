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
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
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

def fetch_bse_deals():
    """Fetches daily BSE Bulk Deals directly from BSE's HTML report page."""
    try:
        url = "https://bseindia.com"
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        tables = pd.read_html(StringIO(resp.text))
        for t in tables:
            cols = [str(c).strip() for c in t.columns]
            if any("Client Name" in c for c in cols) and any("Deal Type" in c for c in cols):
                df = t.copy()
                df.columns = cols
                # Normalize columns: Deal Date, Security Code, Security Name, Client Name, Deal Type, Quantity, Trade Price / Wght. Avg. Price
                df = df.rename(columns={
                    "Security Name": "Stock",
                    "Client Name": "Client",
                    "Deal Type": "Action",
                    "Quantity": "Qty",
                    "Trade Price / Wght. Avg. Price": "Price"
                })
                df["Action"] = df["Action"].replace({"P": "BUY", "S": "SELL"})
                df["Exchange"] = "BSE"
                return df[["Stock", "Client", "Action", "Qty", "Price", "Exchange"]]
    except Exception as e:
        print(f"BSE fetch note: {e}")
    return pd.DataFrame()

def fetch_nse_deals():
    """Fetches daily NSE Bulk Deals via NSE API with session cookie."""
    try:
        session = requests.Session()
        session.headers.update(HEADERS)
        # Initialize cookies on main page
        session.get("https://nseindia.com", timeout=15)
        api_url = "https://nseindia.com"
        resp = session.get(api_url, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            bulk_list = data.get("BULK_DEALS_DATA", [])
            if bulk_list:
                df = pd.DataFrame(bulk_list)
                df = df.rename(columns={
                    "symbol": "Stock",
                    "clientName": "Client",
                    "buySell": "Action",
                    "qty": "Qty",
                    "watp": "Price"
                })
                df["Exchange"] = "NSE"
                return df[["Stock", "Client", "Action", "Qty", "Price", "Exchange"]]
    except Exception as e:
        print(f"NSE fetch note: {e}")
    return pd.DataFrame()

def fetch_tickertape_deals():
    """Fetches Tickertape Market Movers Next.js embedded JSON data."""
    try:
        url = "https://tickertape.in"
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', resp.text)
            if match:
                next_data = json.loads(match.group(1))
                # Recursively search JSON for bulk deal records
                deals = []
                def find_deals(obj):
                    if isinstance(obj, dict):
                        if "clientName" in obj and ("quantity" in obj or "qty" in obj):
                            deals.append(obj)
                        for v in obj.values():
                            find_deals(v)
                    elif isinstance(obj, list):
                        for item in obj:
                            find_deals(item)
                find_deals(next_data)
                if deals:
                    df = pd.DataFrame(deals)
                    df = df.rename(columns={
                        "ticker": "Stock",
                        "name": "Stock",
                        "clientName": "Client",
                        "type": "Action",
                        "action": "Action",
                        "quantity": "Qty",
                        "qty": "Qty",
                        "price": "Price"
                    })
                    df["Exchange"] = "Tickertape"
                    return df
    except Exception as e:
        print(f"Tickertape fetch note: {e}")
    return pd.DataFrame()

def fetch_all_deals():
    frames = []
    sources = []

    bse_df = fetch_bse_deals()
    if not bse_df.empty:
        frames.append(bse_df)
        sources.append(f"BSE ({len(bse_df)})")

    nse_df = fetch_nse_deals()
    if not nse_df.empty:
        frames.append(nse_df)
        sources.append(f"NSE ({len(nse_df)})")

    # If NSE was blocked on cloud IP, try Tickertape JSON as backup
    if nse_df.empty:
        tt_df = fetch_tickertape_deals()
        if not tt_df.empty:
            frames.append(tt_df)
            sources.append(f"Tickertape ({len(tt_df)})")

    if not frames:
        return pd.DataFrame(), "None"
    return pd.concat(frames, ignore_index=True), " + ".join(sources)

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
            <td style="padding:8px; border:1px solid #ddd;"><b>{m['stock']}</b> ({m['exchange']})</td>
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
    df, source = fetch_all_deals()
    if df.empty:
        print("No deal tables fetched (markets may be closed or feeds empty right now).")
        return

    seen = load_seen()
    ist_today = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
    new_matches = []

    pattern = "|".join(re.escape(inv) for inv in INVESTORS)

    for _, row in df.iterrows():
        client = str(row.get("Client", "")).strip()
        action = str(row.get("Action", "")).strip().upper()
        stock = str(row.get("Stock", "")).strip()
        exchange = str(row.get("Exchange", "")).strip()
        qty = clean_number(row.get("Qty", 0))
        price = str(row.get("Price", "N/A")).strip()

        # Filter 1: Must be a BUY
        if action not in ["BUY", "B", "P", "PURCHASE"] and "BUY" not in action:
            continue

        # Filter 2: Quantity strictly above 99,999
        if qty <= MIN_QUANTITY:
            continue

        # Filter 3: Investor name match
        if not re.search(pattern, client, flags=re.IGNORECASE):
            continue

        # Unique fingerprint so you never get duplicate emails
        deal_id = f"{ist_today}|{exchange}|{stock}|{client}|{int(qty)}|{price}"
        if deal_id in seen:
            continue

        seen.add(deal_id)
        new_matches.append({
            "stock": stock,
            "exchange": exchange,
            "action": "BUY",
            "client": client,
            "qty": qty,
            "price": price
        })

    if new_matches:
        send_email(new_matches, source)
        save_seen(seen)
    else:
        print(f"SUCCESS: Checked {len(df)} deals via [{source}]. No new matching BUY deals > 99,999.")

if __name__ == "__main__":
    main()
