# =========================================================
# FILE: test_ttm_margin.py
#
# PURPOSE:
# Test TTM Operating Margin Calculation
#
# METHOD:
# 1. Pull latest 4 quarterly values
# 2. Sum them manually
# 3. Calculate TTM Operating Margin
# =========================================================

# ---------------------------------------------------------
# Import yfinance
# ---------------------------------------------------------
import yfinance as yf


# =========================================================
# TEST TICKER
# =========================================================
ticker_symbol = "QUBT"

ticker = yf.Ticker(
    ticker_symbol
)


# =========================================================
# GET QUARTERLY INCOME STATEMENT
# =========================================================
quarterly_income_statement = (
    ticker.quarterly_income_stmt
)

'''
# =========================================================
# DISPLAY RAW QUARTERLY DATA
# =========================================================
print("\n=================================================")
print("QUARTERLY INCOME STATEMENT")
print("=================================================\n")

print(
    quarterly_income_statement
)


# =========================================================
# DISPLAY AVAILABLE ROW LABELS
# =========================================================
print("\n=================================================")
print("AVAILABLE ROW LABELS")
print("=================================================\n")

print(
    quarterly_income_statement
    .index
    .tolist()
)
'''

# =========================================================
# TRY TO CALCULATE TTM VALUES
# =========================================================
try:

    # -----------------------------------------------------
    # Pull latest 4 quarterly Operating Income values
    # -----------------------------------------------------
    operating_income_quarters = (

        quarterly_income_statement

        .loc["Operating Income"]

        .head(4)
    )

    # -----------------------------------------------------
    # Pull latest 4 quarterly Revenue values
    # -----------------------------------------------------
    revenue_quarters = (

        quarterly_income_statement

        .loc["Total Revenue"]

        .head(4)
    )

    # =====================================================
    # DISPLAY QUARTERLY VALUES
    # =====================================================
    print("\n=================================================")
    print("OPERATING INCOME QUARTERS")
    print("=================================================\n")

    print(
        operating_income_quarters
    )

    print("\n=================================================")
    print("REVENUE QUARTERS")
    print("=================================================\n")

    print(
        revenue_quarters
    )

    # =====================================================
    # CALCULATE TTM VALUES
    # =====================================================
    operating_income_ttm = (
        operating_income_quarters.sum()
    )

    revenue_ttm = (
        revenue_quarters.sum()
    )

    # =====================================================
    # CALCULATE OPERATING MARGIN
    # =====================================================
    operating_margin = (

        operating_income_ttm * 100

        / revenue_ttm
    )

    # =====================================================
    # DISPLAY FINAL RESULTS
    # =====================================================
    print("\n=================================================")
    print("TTM RESULTS")
    print("=================================================\n")

    print(
        f"TTM Operating Income: "
        f"{operating_income_ttm:,.2f}"
    )

    print(
        f"TTM Revenue: "
        f"{revenue_ttm:,.2f}"
    )

    print(
        f"TTM Operating Margin: "
        f"{operating_margin:.2f}%"
    )

except Exception as error:

    print("\n=================================================")
    print("ERROR")
    print("=================================================\n")

    print(error)