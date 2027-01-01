from pe_service import empty_pe_data
# =========================================================
# FILE: app.py
#
# PURPOSE:
# Main Flask application
# =========================================================

# ---------------------------------------------------------
# Flask imports
# ---------------------------------------------------------
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for
)

import uuid
import os
from company_service import get_cached_company_name
from flask import jsonify
from disclosure_service import service as disclosure_service, present as present_disclosures
from features import filing_insights_enabled
from symbols import normalize_symbol

# ---------------------------------------------------------
# Import stock analysis service
# ---------------------------------------------------------
from stock_service import (
    analyze_stock
)

# ---------------------------------------------------------
# Import explicit follow-up question service
# ---------------------------------------------------------
from ai_service import (
    ask_custom_question
)

# =========================================================
# CREATE FLASK APP
# =========================================================
app = Flask(__name__)
app.config["LOCAL_YAHOO_QUOTE_FALLBACK"] = False
app.config["LOCAL_YAHOO_INCOME_FALLBACK"] = False


@app.context_processor
def feature_visibility():
    return {'filing_insights_enabled': filing_insights_enabled()}

# =========================================================
# SECRET KEY
# =========================================================
app.secret_key = os.getenv('FLASK_SECRET_KEY') or os.urandom(32)

# =========================================================
# IN-MEMORY RESULT STORE
# =========================================================
result_store = {}
MAX_STORE_ENTRIES = 50

# =========================================================
# HOME PAGE
# =========================================================
@app.route(
    "/",
    methods=["GET", "POST"]
)
def home():

    # -----------------------------------------------------
    # Initialize values
    # -----------------------------------------------------
    results = []
    summary = ""

    # -----------------------------------------------------
    # Load results by token only for GET requests
    # -----------------------------------------------------
    token = request.args.get("token")
    custom_answer = ""

    if request.method == "GET" and token:
        stored = result_store.get(token)
        if stored:
            results, _, custom_answer = stored

    # =====================================================
    # ONLY RUN ANALYSIS ON POST
    # =====================================================
    if request.method == "POST":

        # -------------------------------------------------
        # Retrieve ticker input
        # -------------------------------------------------
        ticker_input = request.form.get(
            "tickers",
            ""
        )

        # -------------------------------------------------
        # Split tickers
        # -------------------------------------------------
        ticker_symbols = [

            normalize_symbol(ticker)

            for ticker in ticker_input.split(",")

            if ticker.strip()
        ]

        # -------------------------------------------------
        # Analyze each ticker
        # -------------------------------------------------
        for ticker_symbol in ticker_symbols:

            try:

                result = analyze_stock(
                    ticker_symbol,
                    allow_yahoo_quote_fallback=app.config["LOCAL_YAHOO_QUOTE_FALLBACK"],
                    allow_yahoo_income_fallback=app.config["LOCAL_YAHOO_INCOME_FALLBACK"],
                )

                results.append(
                    result
                )

            except Exception as error:

                results.append({
                    **empty_pe_data(),

                    "ticker":
                    ticker_symbol,

                    "company_name":
                    get_cached_company_name(ticker_symbol),

                    "data_error": "Market data could not be loaded. Please try analyzing again.",

                    "current_price":
                    "N/A",

                    "high_52week":
                    "N/A",

                    "difference_percent":
                    "N/A",

                    "current_assets":
                    "N/A",

                    "current_liabilities":
                    "N/A",

                    "ca_cl_ratio":
                    "N/A",

                    "operating_income":
                    "N/A",

                    "total_revenue":
                    "N/A",

                    "operating_margin":
                    "N/A",

                    "operating_income_source":
                    "N/A",

                    "total_revenue_source":
                    "N/A",

                    "fcf_2025":
                    "N/A",

                    "fcf_2024":
                    "N/A",

                    "fcf_2023":
                    "N/A",

                    "fcf_trend":
                    str(error)
                })

        # -------------------------------------------------
        # Store results without using a large session cookie
        # -------------------------------------------------
        token = str(uuid.uuid4())
        result_store[token] = (results, summary, "")

        if len(result_store) > MAX_STORE_ENTRIES:
            result_store.pop(next(iter(result_store)))

        return redirect(url_for("home", token=token))

    # =====================================================
    # RETURN PAGE
    # =====================================================
    # Disk reads only: reopening comparisons must never make a filing or AI call.
    for result in results:
        result['filing_insights'] = present_disclosures(disclosure_service.cached(result['ticker']))
    return render_template(
        "index.html",
        results=results,
        custom_answer=custom_answer,
        token=token
    )

@app.get("/how-to")
@app.get("/how-it-works")
def how_it_works():
    # Retain the existing comparison when navigating back from the guide.
    token = request.args.get("token")
    return render_template("how_it_works.html", token=token)


@app.post('/filing-insights')
def filing_insights():
    if not filing_insights_enabled():
        return jsonify(error='Filing insights are disabled. Saved data has been kept.'), 403
    body = request.get_json(silent=True) or {}
    stored = result_store.get(body.get('token', ''))
    ticker = body.get('ticker')
    if not stored or not isinstance(ticker, str):
        return jsonify(error='Reopen your comparison before checking a filing.'), 400
    results, summary, custom_answer = stored
    result = next((row for row in results if row['ticker'] == ticker), None)
    if result is None:
        return jsonify(error='This company is not in the comparison.'), 400
    try:
        insights = present_disclosures(disclosure_service.check(ticker))
    except ValueError as error:
        return jsonify(error=str(error)), 422
    except Exception:
        return jsonify(error='Unable to check SEC right now. Existing saved insights were kept.'), 503
    result['filing_insights'] = insights
    result_store[body['token']] = (results, summary, custom_answer)
    return jsonify(fragments={category: render_template('_filing_insights.html', result=result,
        insights=insights, disclosure_category=category) for category in ('valuation_earnings', 'growth_profitability', 'cash_debt')})


# =========================================================
# ASK CUSTOM QUESTION
# =========================================================
@app.route(
    "/ask",
    methods=["POST"]
)
def ask():

    token = request.form.get("token")
    user_question = request.form.get("question", "").strip()
    custom_answer = ""
    results = []
    summary = ""

    if token:
        stored = result_store.get(token)
        if stored:
            results, summary, _ = stored

    if results and user_question:
        try:
            custom_answer = ask_custom_question(
                results,
                user_question
            )
        except Exception:
            custom_answer = (
                "Unable to answer the custom question."
            )

    if token:
        result_store[token] = (results, summary, custom_answer)

    return redirect(url_for("home", token=token))


# =========================================================
# RUN APPLICATION
# =========================================================
if __name__ == "__main__":
    app.config["LOCAL_YAHOO_QUOTE_FALLBACK"] = True
    app.config["LOCAL_YAHOO_INCOME_FALLBACK"] = True
    app.run(host="127.0.0.1", debug=False)
