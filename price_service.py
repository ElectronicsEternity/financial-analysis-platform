# =========================================================
# FILE: price_service.py
#
# PURPOSE:
# ONLY handles current stock price logic
# =========================================================

# =========================================================
# GET CURRENT STOCK PRICE
# =========================================================
def get_current_price(ticker):

    # fast_info:
    # faster lightweight stock data
    current_price = ticker.fast_info.get(
        "lastPrice"
    )

    return current_price