from pe_service import pe_prompt_text, PE_ASSESSMENT
from features import filing_insights_enabled
# =========================================================
# FILE: ai_service.py
#
# PURPOSE:
# Answer explicit financial follow-up questions
# =========================================================

# ---------------------------------------------------------
# Load environment variables
# ---------------------------------------------------------
from dotenv import load_dotenv

# ---------------------------------------------------------
# Access environment variables
# ---------------------------------------------------------
import os

# ---------------------------------------------------------
# OpenAI SDK
# ---------------------------------------------------------
from openai import OpenAI


# =========================================================
# LOAD ENVIRONMENT VARIABLES
# =========================================================
load_dotenv()


# =========================================================
# GET API KEY
# =========================================================
api_key = os.getenv(
    "OPENAI_API_KEY"
)


# =========================================================
# CREATE OPENAI CLIENT
# =========================================================
client = OpenAI(api_key=api_key) if api_key and api_key != 'your_openai_api_key_here' else None


# =========================================================
# BUILD STOCK DATA TEXT
# =========================================================
def build_stock_data_text(results):

    stock_text = ""

    for result in results:

        stock_text += f"""

Ticker:
{result['ticker']}

Company:
{result['company_name']}

Current Price:
{result['current_price']}

52-Week High:
{result['high_52week']}

Percent From High:
{result['difference_percent']}%

Current Assets:
{result['current_assets']}

Current Liabilities:
{result['current_liabilities']}

CA to CL Ratio:
{result['ca_cl_ratio']}

Operating Income:
{result['operating_income']}

Total Revenue:
{result['total_revenue']}

Net Income (TTM):
{result.get('net_income', 'N/A')}

Operating Margin (TTM only; no annual fallback):
{result['operating_margin']}%
Period: {result.get('operating_margin_period', 'N/A')} ending {result.get('operating_margin_period_end', 'N/A')}
Operating income field: {result.get('operating_income_source', 'N/A')}
Revenue field: {result.get('total_revenue_source', 'N/A')}

FCF Trend:
{result['fcf_trend']}

"""

        stock_text += "\nP/E valuation context:\n" + pe_prompt_text(result) + "\n"

        if result.get('operating_margin_history'):
            stock_text += "\nAnnual revenue and profit (Yahoo annual statements; separate from current TTM):\n"
            for year in result['operating_margin_history']:
                stock_text += f"{year.get('operating_margin_period_end', 'N/A')}: revenue {year.get('total_revenue', 'N/A')}; operating income {year.get('operating_income', 'N/A')}; net income {year.get('net_income', 'N/A')}\n"

        if result.get('cash_generation'):
            stock_text += "\nCash generation and investment (Yahoo cash-flow statements; cash CapEx is positive spending):\n"
            cash = result['cash_generation']
            for row in [cash.get('ttm', {}), *cash.get('annual', [])]:
                ratio = row.get('capex_to_operating_cash_flow', 'N/A')
                ratio_display = f"{ratio}%" if isinstance(ratio, (int, float)) else ratio
                stock_text += (f"{row.get('period', 'N/A')} ending {row.get('period_end', 'N/A')}: "
                               f"operating cash flow {row.get('operating_cash_flow', 'N/A')}; "
                               f"cash capital expenditure {row.get('cash_capital_expenditure', 'N/A')}; "
                               f"calculated FCF remaining {row.get('free_cash_flow_remaining', 'N/A')}; "
                               f"CapEx/operating cash flow {ratio_display}\n")

        if result.get('balance_history'):
            stock_text += "\nAnnual assets and total debt including finance and operating leases (SEC balance sheets; matching dates/currency):\n"
            for row in result['balance_history']:
                stock_text += f"{row.get('period_end', 'N/A')} {row.get('currency', 'N/A')}: total assets {row.get('total_assets', 'N/A')}; total debt {row.get('total_debt', 'N/A')}; assets/debt {row.get('assets_to_debt', 'N/A')} times; annual combined interest (expensed plus capitalized, SEC matching year/currency) {row.get('combined_interest', 'N/A')}\n"
        if result.get('net_debt'):
            net = result['net_debt']
            stock_text += f"Net debt (total debt minus matched cash/equivalents): {net.get('display_amount', 'N/A')} {net.get('currency', 'N/A')}; latest SEC balance sheet; debt includes finance and operating leases; date {net.get('period_end', 'N/A')}. Negative means net cash. Not calculated from partial identified SEC borrowings.\n"

        insights = result.get('filing_insights')
        if insights and filing_insights_enabled():
            stock_text += "\nSEC filing context (AI interpretations, not independently verified facts):\n"
            stock_text += f"Form {insights['filing']['form']}; period end {insights['filing']['report_date']}; filed {insights['filing']['filed']}\n"
            seen = set()
            for group in insights['categories'].values():
                for finding in group:
                    if finding['id'] in seen:
                        continue
                    seen.add(finding['id'])
                    stock_text += f"{finding['period']} [{finding['disclosure_type']}; {finding['interpretation_basis']}]: {finding['summary']} {finding['why_it_matters']}\n"
            stock_text += "Limitations: " + "; ".join(insights.get('limitations', [])) + "\n"

    return stock_text


# =========================================================
# ANSWER CUSTOM USER QUESTION
# =========================================================
def ask_custom_question(

    results,

    user_question
):

    # -----------------------------------------------------
    # Build stock text
    # -----------------------------------------------------
    stock_text = build_stock_data_text(
        results
    )

    # -----------------------------------------------------
    # Create dynamic prompt
    # -----------------------------------------------------
    prompt = f"""
You are a professional financial analyst.

{PE_ASSESSMENT}

Answer the user's question using ONLY the stock data provided.

Format the answer as HTML only, with:
- <h3> section headers where helpful
- <ul> and <li> bullet lists for data or recommendations
- <strong> for key points
- plain paragraphs otherwise
- no markdown syntax
- concise readable output

User Question:

{user_question}

Stock Data:

{stock_text}
"""

    # -----------------------------------------------------
    # OpenAI request
    # -----------------------------------------------------
    if client is None:
        raise ValueError('Set OPENAI_API_KEY to enable AI follow-up questions.')
    response = client.chat.completions.create(

        model="gpt-4.1-mini",

        messages=[

            {
                "role": "user",

                "content": prompt
            }
        ]
    )

    return response.choices[0].message.content
