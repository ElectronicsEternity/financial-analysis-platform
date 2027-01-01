# =========================================================
# FILE: test_company_name.py
#
# PURPOSE:
# Test company name retrieval from yfinance
#
# FEATURES:
# - Tests longName
# - Tests shortName
# - Displays entire info dictionary keys
# =========================================================

# ---------------------------------------------------------
# Import yfinance
# ---------------------------------------------------------
import yfinance as yf


# =========================================================
# INPUT TICKER
# =========================================================
ticker_symbol = "V"

ticker = yf.Ticker(
    ticker_symbol
)


# =========================================================
# DISPLAY TICKER
# =========================================================
print("\n=================================================")
print("TICKER")
print("=================================================\n")

print(
    ticker_symbol
)


# =========================================================
# TEST LONG NAME
# =========================================================
print("\n=================================================")
print("LONG NAME")
print("=================================================\n")

try:

    long_name = (
        ticker.info.get(
            "longName"
        )
    )

    print(long_name)

except Exception as error:

    print(error)


# =========================================================
# TEST SHORT NAME
# =========================================================
print("\n=================================================")
print("SHORT NAME")
print("=================================================\n")

try:

    short_name = (
        ticker.info.get(
            "shortName"
        )
    )

    print(short_name)

except Exception as error:

    print(error)


# =========================================================
# DISPLAY AVAILABLE INFO KEYS
# =========================================================
print("\n=================================================")
print("AVAILABLE INFO KEYS")
print("=================================================\n")

try:

    info_keys = (
        ticker.info.keys()
    )

    for key in info_keys:

        print(key)

except Exception as error:

    print(error)