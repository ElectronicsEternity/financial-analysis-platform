# =========================================================
# FILE: test_bank_financial_labels.py
#
# PURPOSE:
# Display ALL possible:
# - Revenue-related labels
# - Operating income-related labels
#
# For bank stocks like:
# - Citigroup (C)
# - JPM
# - BAC
#
# This helps identify:
# - Yahoo Finance naming conventions
# - Missing labels
# - Banking-specific financial fields
# =========================================================

# ---------------------------------------------------------
# Import yfinance
# ---------------------------------------------------------
import yfinance as yf


# =========================================================
# INPUT TICKER
# =========================================================
ticker_symbol = "C"

ticker = yf.Ticker(
    ticker_symbol
)


# =========================================================
# LOAD FINANCIAL STATEMENTS
# =========================================================
financials = ticker.financials


# =========================================================
# DISPLAY ALL INDEX LABELS
# =========================================================
print("\n=================================================")
print("ALL FINANCIAL LABELS")
print("=================================================\n")

for label in financials.index:

    print(label)


# =========================================================
# REVENUE-RELATED LABELS
# =========================================================
print("\n=================================================")
print("REVENUE RELATED LABELS")
print("=================================================\n")

revenue_keywords = [

    "revenue",

    "interest",

    "sales"
]

for label in financials.index:

    lower_label = label.lower()

    if any(

        keyword in lower_label

        for keyword in revenue_keywords
    ):

        print("\n---------------------------------------------")
        print(label)
        print("---------------------------------------------")

        try:

            values = financials.loc[label]

            print(values)

        except Exception as error:

            print(error)


# =========================================================
# OPERATING INCOME RELATED LABELS
# =========================================================
print("\n=================================================")
print("OPERATING INCOME RELATED LABELS")
print("=================================================\n")

income_keywords = [

    "operating",

    "income",

    "ebit",

    "profit",

    "pretax",

    "pre-tax"
]

for label in financials.index:

    lower_label = label.lower()

    if any(

        keyword in lower_label

        for keyword in income_keywords
    ):

        print("\n---------------------------------------------")
        print(label)
        print("---------------------------------------------")

        try:

            values = financials.loc[label]

            print(values)

        except Exception as error:

            print(error)