import time
import hmac
import hashlib
import json
import requests
from datetime import datetime

# =========================
# CONFIG
# =========================
API_KEY = "your_api_key"
API_SECRET = "your_api_secret"

COINS = ["BTC", "ETH", "SOL", "DOGE"]

USE_PERCENT = 0.98        # keep 2% buffer for fees 
DRY_RUN = True            # set False to place real orders
MIN_ORDER_INR = 200       # skip if per-coin allocation too low
QTY_PRECISION = 8         # basic quantity rounding for v1

BASE_URL = "https://api.coindcx.com"
LOG_FILE = "trade_log.jsonl"
RUN_ID = datetime.utcnow().strftime("%Y%m%d_%H%M%S")


# =========================
# HELPERS
# =========================
def sign(payload):
    secret_bytes = bytes(API_SECRET, encoding="utf-8")
    json_payload = json.dumps(payload, separators=(",", ":"))
    signature = hmac.new(secret_bytes, json_payload.encode(), hashlib.sha256).hexdigest()
    return signature, json_payload


def private_post(endpoint, payload):
    url = BASE_URL + endpoint
    payload["timestamp"] = int(time.time() * 1000)

    signature, json_payload = sign(payload)

    headers = {
        "X-AUTH-APIKEY": API_KEY,
        "X-AUTH-SIGNATURE": signature,
        "Content-Type": "application/json"
    }

    response = requests.post(url, data=json_payload, headers=headers, timeout=15)
    response.raise_for_status()
    return response.json()


def log_result(result):
    with open(LOG_FILE, "a") as f:
        f.write(json.dumps(result) + "\n")


# =========================
# API FUNCTIONS
# =========================
def get_inr_balance():
    try:
        data = private_post("/exchange/v1/users/balances", {})
        for item in data:
            if item["currency"] == "INR":
                return float(item["balance"])
        return 0.0
    except Exception as e:
        raise Exception(f"Failed to fetch INR balance: {e}")


def get_price(symbol):
    try:
        url = BASE_URL + "/exchange/ticker"
        data = requests.get(url, timeout=15).json()

        for item in data:
            if item["market"] == symbol:
                return float(item["last_price"])

        return None
    except Exception as e:
        raise Exception(f"Failed to fetch price for {symbol}: {e}")


def place_market_order(symbol, qty):
    try:
        payload = {
            "side": "buy",
            "order_type": "market_order",
            "market": symbol,
            "total_quantity": qty
        }
        return private_post("/exchange/v1/orders/create", payload)
    except Exception as e:
        raise Exception(f"Failed to place market order for {symbol}: {e}")


# =========================
# MAIN LOGIC
# =========================
def run():
    print("\n==============================")
    print("CoinDCX Equal Allocation Buyer")
    print("==============================")
    print(f"Run ID: {RUN_ID}\n")

    if not COINS:
        print("No coins provided in COINS list.")
        return

    try:
        balance = get_inr_balance()
    except Exception as e:
        print(str(e))
        return

    usable_balance = balance * USE_PERCENT
    per_coin = usable_balance / len(COINS)

    print(f"INR Balance: ₹{balance:.2f}")
    print(f"Usable Balance ({USE_PERCENT*100:.0f}%): ₹{usable_balance:.2f}")
    print(f"Coins to buy: {COINS}")
    print(f"Per-coin allocation: ₹{per_coin:.2f}")

    if per_coin < MIN_ORDER_INR:
        print(f"\n Per-coin allocation is below minimum threshold of ₹{MIN_ORDER_INR}.")
        print("Reduce number of coins or add more balance.")
        return

    if not DRY_RUN:
        confirm = input("\n LIVE MODE: Execute market buys? (yes/no): ").strip().lower()
        if confirm != "yes":
            print("Aborted.")
            return

    summary = []
    total_estimated_spend = 0.0
    success_count = 0
    skipped_count = 0
    failed_count = 0

    for coin in COINS:
        coin = coin.upper()
        symbol = f"{coin}INR"

        print(f"\n------------------------------")
        print(f"Processing {coin} ({symbol})")
        print(f"------------------------------")

        try:
            price = get_price(symbol)

            if not price:
                result = {
                    "run_id": RUN_ID,
                    "time": datetime.utcnow().isoformat(),
                    "coin": coin,
                    "symbol": symbol,
                    "status": "skipped",
                    "reason": "price_not_found"
                }
                print("Skipped: price not found / invalid market")
                log_result(result)
                summary.append(result)
                skipped_count += 1
                continue

            qty = round(per_coin / price, QTY_PRECISION)

            if qty <= 0:
                result = {
                    "run_id": RUN_ID,
                    "time": datetime.utcnow().isoformat(),
                    "coin": coin,
                    "symbol": symbol,
                    "status": "skipped",
                    "reason": "qty_zero_after_rounding"
                }
                print("Skipped: quantity became 0 after rounding")
                log_result(result)
                summary.append(result)
                skipped_count += 1
                continue

            est_amount = round(qty * price, 2)

            print(f"Price: ₹{price}")
            print(f"Qty: {qty}")
            print(f"Estimated spend: ₹{est_amount}")

            if DRY_RUN:
                result = {
                    "run_id": RUN_ID,
                    "time": datetime.utcnow().isoformat(),
                    "coin": coin,
                    "symbol": symbol,
                    "price": price,
                    "qty": qty,
                    "amount_inr": est_amount,
                    "status": "dry_run"
                }
                print("DRY RUN → no order placed")
                log_result(result)
                summary.append(result)
                total_estimated_spend += est_amount
                success_count += 1
                continue

            order_result = place_market_order(symbol, qty)

            result = {
                "run_id": RUN_ID,
                "time": datetime.utcnow().isoformat(),
                "coin": coin,
                "symbol": symbol,
                "price": price,
                "qty": qty,
                "amount_inr": est_amount,
                "status": "submitted",
                "exchange_response": order_result
            }

            print("Order submitted")
            log_result(result)
            summary.append(result)
            total_estimated_spend += est_amount
            success_count += 1

        except Exception as e:
            result = {
                "run_id": RUN_ID,
                "time": datetime.utcnow().isoformat(),
                "coin": coin,
                "symbol": symbol,
                "status": "failed",
                "reason": str(e)
            }
            print(f"FAILED → {e}")
            log_result(result)
            summary.append(result)
            failed_count += 1

    print("\n==============================")
    print("SUMMARY")
    print("==============================")
    print(f"Run ID: {RUN_ID}")
    print(f"Successful / Dry-run coins: {success_count}")
    print(f"Skipped coins: {skipped_count}")
    print(f"Failed coins: {failed_count}")
    print(f"Total estimated spend: ₹{total_estimated_spend:.2f}")
    print("\nDetailed Results:")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    run()