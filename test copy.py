import requests
import math
import pandas as pd
from dhanhq import dhanhq, DhanContext
import yfinance as yf
from datetime import datetime, timedelta

# ============ CONFIG ============
CLIENT_ID = "1101433495"
ACCESS_TOKEN = "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzUxMiJ9.eyJpc3MiOiJkaGFuIiwicGFydG5lcklkIjoiIiwiZXhwIjoxNzc0MjAwNDcwLCJpYXQiOjE3NzQxMTQwNzAsInRva2VuQ29uc3VtZXJUeXBlIjoiU0VMRiIsIndlYmhvb2tVcmwiOiIiLCJkaGFuQ2xpZW50SWQiOiIxMTAxNDMzNDk1In0.CE1Kbdj3hVPELImZy1CJMUjMWUJqZOTr5ApfpgVHsvCFGVg9qO0gQmBsfxopspx1O4JQ2lLFKxJPSNjI3_6ijg"


LOT_SIZE = 65
STRIKE_STEP = 50
LOTS = 1
QUANTITY = LOTS * LOT_SIZE
# =================================


def get_market_data(backtest_date=None):
    if backtest_date:
        # Fetch historical data using yfinance for the input date, using opening price
        nifty_ticker = yf.Ticker("^NSEI")
        vix_ticker = yf.Ticker("^INDIAVIX")
        date_obj = datetime.strptime(backtest_date, '%Y-%m-%d')
        start_date = date_obj.strftime('%Y-%m-%d')
        end_date = (date_obj + timedelta(days=1)).strftime('%Y-%m-%d')
        nifty_hist = nifty_ticker.history(start=start_date, end=end_date)
        vix_hist = vix_ticker.history(start=start_date, end=end_date)
        if not nifty_hist.empty and not vix_hist.empty:
            nifty = float(nifty_hist['Open'].iloc[0])
            vix = float(vix_hist['Open'].iloc[0])
            print(f"VIX data picked up from: {vix_hist.index[0]} (open price)")
            print(f"NIFTY data picked up from: {nifty_hist.index[0]} (open price)")
        else:
            print("❌ Historical data not found for the given date")
            return None, None
    else:
        # Original live data fetch
        url = "https://www.nseindia.com/api/allIndices"

        headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "application/json"
        }

        session = requests.Session()
        session.get("https://www.nseindia.com", headers=headers)

        response = session.get(url, headers=headers)
        data = response.json()

        nifty = None
        vix = None

        for item in data['data']:
            if item['index'] == 'NIFTY 50':
                nifty = float(item['last'])
            elif item['index'] == 'INDIA VIX':
                vix = float(item['last'])

        if nifty and vix:
            current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            print(f"VIX data picked up at: {current_time} (live last price)")
            print(f"NIFTY data picked up at: {current_time} (live last price)")

    return nifty, vix


def round_to_strike(price):
    return round(price / STRIKE_STEP) * STRIKE_STEP


def get_security_id(df, strike, option_type):
    df['SEM_EXPIRY_DATE'] = pd.to_datetime(df['SEM_EXPIRY_DATE'], errors='coerce')

    nifty_df = df[
        (df['SEM_TRADING_SYMBOL'].str.contains('NIFTY')) &
        (df['SEM_OPTION_TYPE'] == option_type)
    ]

    nearest_expiry = nifty_df['SEM_EXPIRY_DATE'].min()

    filtered = nifty_df[
        (nifty_df['SEM_EXPIRY_DATE'] == nearest_expiry) &
        (nifty_df['SEM_STRIKE_PRICE'] == strike)
    ]

    if filtered.empty:
        raise Exception(f"{option_type} strike not found!")

    # Return as integer (API expects numeric ID list)
    return int(filtered.iloc[0]['SEM_SMST_SECURITY_ID'])


# ============ MAIN FLOW ============

# Step 0: Check for backtest date
backtest_date_input = input("Enter backtest date (YYYY-MM-DD) or press enter for live mode: ").strip()
backtest_date = backtest_date_input if backtest_date_input else None

if backtest_date:
    print(f"Backtesting for date: {backtest_date} (using opening prices)")
else:
    print("Running in live mode")

# Step 1: Market Data
nifty, vix = get_market_data(backtest_date)

if not nifty or not vix:
    print("❌ Market data not found")
    exit()

# Step 2: VIX Calculation
vix_weekly = vix / math.sqrt(52)
percent_move = vix_weekly / 100
move = nifty * percent_move

upper = nifty + move
lower = nifty - move

# Step 3: Strikes
call_strike = round_to_strike(upper)
put_strike = round_to_strike(lower)

# Step 4: Load Instrument File
df = pd.read_csv("api-scrip-master.csv", low_memory=False)

# Step 5: Security IDs
call_id = get_security_id(df, call_strike, 'CE')
put_id = get_security_id(df, put_strike, 'PE')

# Step 6: Connect Dhan
context = DhanContext(CLIENT_ID, ACCESS_TOKEN)
dhan = dhanhq(context)

# Step 7: Get LTP
instruments = {
    "NSE_FNO": [int(call_id), int(put_id)]
}

print("\nDEBUG:")
print("CALL ID:", call_id)
print("PUT ID:", put_id)
print("Instruments:", instruments)

response = dhan.quote_data(instruments)

if response['status'] != 'success':
    print("❌ Error fetching LTP:", response)
    # Market may be closed, fallback to historical price lookup
    # Continue and try to use last available data

call_key = str(call_id)
put_key = str(put_id)

quote_data = response.get('data', {}).get('data', {}).get('NSE_FNO', {})
call_data = quote_data.get(call_key) or quote_data.get(str(call_key))
put_data = quote_data.get(put_key) or quote_data.get(str(put_key))

call_ltp = None
put_ltp = None

if call_data:
    call_ltp = call_data.get('last_price')
if put_data:
    put_ltp = put_data.get('last_price')

# If no real-time price, try historical daily data as fallback
if call_ltp is None or put_ltp is None:
    print("Fallback: market closed or missing quote, fetching historical data...")
    if backtest_date:
        adjusted_date = datetime.strptime(backtest_date, '%Y-%m-%d')
        from_date = adjusted_date.strftime('%d-%m-%Y')
        to_date = from_date
    else:
        today = datetime.now()
        yesterday = today - timedelta(days=1)
        from_date = yesterday.strftime('%d-%m-%Y')
        to_date = from_date

    def get_last_close(sec_id):
        resp = dhan.historical_daily_data(sec_id, 'NSE_FNO', 'OPTION', from_date, to_date)
        if resp.get('status') == 'success':
            # Attempt to extract last close price from response structure
            data_value = resp.get('data')
            if isinstance(data_value, dict):
                for key in ['close', 'last_price', 'lastClose', 'close_price']:
                    if key in data_value:
                        return data_value[key]
                # maybe nested format: {'data': [{'close':...}]}
                nested = data_value.get('data') if isinstance(data_value.get('data'), list) else None
                if nested and len(nested) > 0 and isinstance(nested[0], dict):
                    return nested[0].get('close') or nested[0].get('last_price')
        return None

    if call_ltp is None:
        call_ltp = get_last_close(call_id)
    if put_ltp is None:
        put_ltp = get_last_close(put_id)

    if call_ltp is None or put_ltp is None:
        print(f"Unable to resolve call_ltp ({call_ltp}) or put_ltp ({put_ltp}) from fallback data")
        exit(1)

# Optional better pricing
call_price = call_ltp - 1
put_price = put_ltp - 1

# ============ ORDER PREVIEW ============

print("\n================ ORDER PREVIEW ================")

print(f"NIFTY VALUE        : {nifty}")
print(f"INDIA VIX          : {vix}")
print(f"EXPECTED MOVE      : ±{move:.2f}")

print("\n----- STRIKES -----")
print(f"CALL STRIKE        : {call_strike}")
print(f"PUT STRIKE         : {put_strike}")

print("\n----- SECURITY -----")
print(f"CALL SECURITY ID   : {call_id}")
print(f"PUT SECURITY ID    : {put_id}")

print("\n----- LTP -----")
print(f"CALL LTP           : {call_ltp}")
print(f"PUT LTP            : {put_ltp}")

print("\n----- FINAL ORDER -----")
print(f"SELL CALL          : {QUANTITY} @ {call_price}")
print(f"SELL PUT           : {QUANTITY} @ {put_price}")

print("================================================\n")

# ============ CONFIRMATION ============

confirm = input("Do you want to place the order? (yes/no): ")

if confirm.lower() == "yes":

    # SELL CALL
    dhan.place_order(
        security_id=call_id,
        exchange_segment="NSE_FNO",
        transaction_type="SELL",
        quantity=QUANTITY,
        order_type="LIMIT",
        price=call_price,
        product_type="INTRADAY"
    )

    # SELL PUT
    dhan.place_order(
        security_id=put_id,
        exchange_segment="NSE_FNO",
        transaction_type="SELL",
        quantity=QUANTITY,
        order_type="LIMIT",
        price=put_price,
        product_type="INTRADAY"
    )

    print("✅ Orders Placed Successfully")

else:
    print("❌ Order Cancelled")
