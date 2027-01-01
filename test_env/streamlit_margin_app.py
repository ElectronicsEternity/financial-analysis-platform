# =========================================================
# FILE: streamlit_margin_app.py
#
# PURPOSE:
# Multi-Stock Operating Margin Explorer
#
# FEATURES:
# - Multiple tickers
# - TTM / Annual toggle
# - Quarterly breakdown
# - Single combined table
# - Sortable dataframe
#
# EXAMPLE INPUT:
# NVDA, AMD, AVGO, QCOM
# =========================================================

# ---------------------------------------------------------
# Import libraries
# ---------------------------------------------------------
import streamlit as st

import yfinance as yf

import pandas as pd


# =========================================================
# FORMAT LARGE NUMBERS
# =========================================================
def format_large_number(value):

    if value is None:

        return "N/A"

    value = float(value)

    # -----------------------------------------------------
    # Trillion
    # -----------------------------------------------------
    if abs(value) >= 1_000_000_000_000:

        return f"{value / 1_000_000_000_000:.2f}T"

    # -----------------------------------------------------
    # Billion
    # -----------------------------------------------------
    if abs(value) >= 1_000_000_000:

        return f"{value / 1_000_000_000:.2f}B"

    # -----------------------------------------------------
    # Million
    # -----------------------------------------------------
    if abs(value) >= 1_000_000:

        return f"{value / 1_000_000:.2f}M"

    # -----------------------------------------------------
    # Thousand
    # -----------------------------------------------------
    if abs(value) >= 1_000:

        return f"{value / 1_000:.2f}K"

    return f"{value:.2f}"


# =========================================================
# STREAMLIT PAGE CONFIG
# =========================================================
st.set_page_config(

    page_title="Operating Margin Explorer",

    layout="wide"
)


# =========================================================
# PAGE TITLE
# =========================================================
st.title(
    "📊 Multi-Stock Operating Margin Explorer"
)


# =========================================================
# MULTI-TICKER INPUT
# =========================================================
ticker_input = st.text_input(

    "Enter Stock Tickers (comma separated)",

    value="NVDA, AMD, AVGO"
)


# =========================================================
# CLEAN TICKER LIST
# =========================================================
ticker_list = [

    ticker.strip().upper()

    for ticker in ticker_input.split(",")

    if ticker.strip()
]


# =========================================================
# VIEW TOGGLE
# =========================================================
view_mode = st.radio(

    "Select Financial View",

    [

        "TTM",

        "Annual"
    ],

    horizontal=True
)


# =========================================================
# ANALYZE BUTTON
# =========================================================
analyze_button = st.button(
    "Analyze"
)


# =========================================================
# OPERATING INCOME LABELS
# =========================================================
operating_income_labels = [

    "Operating Income",

    "Operating Income As Reported",

    "EBIT"
]


# =========================================================
# REVENUE LABELS
# =========================================================
revenue_labels = [

    "Total Revenue",

    "Revenue",

    "Operating Revenue"
]


# =========================================================
# RUN ANALYSIS
# =========================================================
if analyze_button:

    # -----------------------------------------------------
    # Final comparison table
    # -----------------------------------------------------
    all_results = []

    # =====================================================
    # LOOP THROUGH TICKERS
    # =====================================================
    for ticker_symbol in ticker_list:

        try:

            # -------------------------------------------------
            # Create ticker object
            # -------------------------------------------------
            ticker = yf.Ticker(
                ticker_symbol
            )

            # =================================================
            # TTM VIEW
            # =================================================
            if view_mode == "TTM":

                # ---------------------------------------------
                # Retrieve quarterly income statement
                # ---------------------------------------------
                quarterly_income_statement = (
                    ticker.quarterly_income_stmt
                )

                # ---------------------------------------------
                # Find operating income row
                # ---------------------------------------------
                operating_income_row = None

                for label in operating_income_labels:

                    if label in quarterly_income_statement.index:

                        operating_income_row = (

                            quarterly_income_statement
                            .loc[label]
                            .head(4)
                        )

                        break

                # ---------------------------------------------
                # Find revenue row
                # ---------------------------------------------
                revenue_row = None

                for label in revenue_labels:

                    if label in quarterly_income_statement.index:

                        revenue_row = (

                            quarterly_income_statement
                            .loc[label]
                            .head(4)
                        )

                        break

                # ---------------------------------------------
                # Validate rows
                # ---------------------------------------------
                if (

                    operating_income_row is None

                    or

                    revenue_row is None
                ):

                    continue

                # =============================================
                # QUARTERLY BREAKDOWN
                # =============================================
                for quarter in operating_income_row.index:

                    operating_income = (
                        operating_income_row[quarter]
                    )

                    revenue = (
                        revenue_row[quarter]
                    )

                    # -----------------------------------------
                    # Prevent divide-by-zero
                    # -----------------------------------------
                    if revenue == 0:

                        margin = 0

                    else:

                        margin = (

                            operating_income * 100

                            / revenue
                        )

                    all_results.append({

                        "Ticker":
                        ticker_symbol,

                        "View":
                        "Quarterly",

                        "Period":
                        quarter.strftime(
                            "%Y-%m-%d"
                        ),

                        "Revenue":
                        format_large_number(
                            revenue
                        ),

                        "Operating Income":
                        format_large_number(
                            operating_income
                        ),

                        "Operating Margin (%)":
                        round(
                            margin,
                            2
                        )
                    })

                # =============================================
                # TTM TOTALS
                # =============================================
                total_operating_income = (
                    operating_income_row.sum()
                )

                total_revenue = (
                    revenue_row.sum()
                )

                # ---------------------------------------------
                # Prevent divide-by-zero
                # ---------------------------------------------
                if total_revenue == 0:

                    total_margin = 0

                else:

                    total_margin = (

                        total_operating_income * 100

                        / total_revenue
                    )

                # =============================================
                # ADD TTM SUMMARY ROW
                # =============================================
                all_results.append({

                    "Ticker":
                    ticker_symbol,

                    "View":
                    "TTM Total",

                    "Period":
                    "TTM",

                    "Revenue":
                    format_large_number(
                        total_revenue
                    ),

                    "Operating Income":
                    format_large_number(
                        total_operating_income
                    ),

                    "Operating Margin (%)":
                    round(
                        total_margin,
                        2
                    )
                })

            # =================================================
            # ANNUAL VIEW
            # =================================================
            else:

                # ---------------------------------------------
                # Retrieve annual financials
                # ---------------------------------------------
                financials = (
                    ticker.financials
                )

                # ---------------------------------------------
                # Find operating income row
                # ---------------------------------------------
                operating_income_row = None

                for label in operating_income_labels:

                    if label in financials.index:

                        operating_income_row = (
                            financials.loc[label]
                        )

                        break

                # ---------------------------------------------
                # Find revenue row
                # ---------------------------------------------
                revenue_row = None

                for label in revenue_labels:

                    if label in financials.index:

                        revenue_row = (
                            financials.loc[label]
                        )

                        break

                # ---------------------------------------------
                # Validate rows
                # ---------------------------------------------
                if (

                    operating_income_row is None

                    or

                    revenue_row is None
                ):

                    continue

                # =============================================
                # ANNUAL BREAKDOWN
                # =============================================
                for year in operating_income_row.index:

                    operating_income = (
                        operating_income_row[year]
                    )

                    revenue = (
                        revenue_row[year]
                    )

                    # -----------------------------------------
                    # Prevent divide-by-zero
                    # -----------------------------------------
                    if revenue == 0:

                        margin = 0

                    else:

                        margin = (

                            operating_income * 100

                            / revenue
                        )

                    all_results.append({

                        "Ticker":
                        ticker_symbol,

                        "View":
                        "Annual",

                        "Period":
                        year.strftime(
                            "%Y-%m-%d"
                        ),

                        "Revenue":
                        format_large_number(
                            revenue
                        ),

                        "Operating Income":
                        format_large_number(
                            operating_income
                        ),

                        "Operating Margin (%)":
                        round(
                            margin,
                            2
                        )
                    })

        except Exception as error:

            st.error(
                f"{ticker_symbol}: {error}"
            )

    # =====================================================
    # DISPLAY FINAL TABLE
    # =====================================================
    if all_results:

        st.subheader(
            "Operating Margin Comparison"
        )

        dataframe = pd.DataFrame(
            all_results
        )

        # -------------------------------------------------
        # Display dataframe
        # -------------------------------------------------
        st.dataframe(

            dataframe,

            use_container_width=True
        )

    else:

        st.warning(
            "No valid financial data found."
        )