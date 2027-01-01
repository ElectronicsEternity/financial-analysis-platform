# =========================================================
# FILE: high_service.py
#
# PURPOSE:
# ONLY handles 52-week high logic
# =========================================================


# =========================================================
# GET 52-WEEK HIGH
# =========================================================
def get_52week_high(ticker):

    # info:
    # detailed stock information
    high_52week = ticker.info.get(
        "fiftyTwoWeekHigh"
    )

    return high_52week