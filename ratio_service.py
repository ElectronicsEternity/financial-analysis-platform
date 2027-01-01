# =========================================================
# FILE: ratio_service.py
#
# PURPOSE:
# Calculate:
#
# CA to CL Ratio
#
# Formula:
#
# Current Assets / Current Liabilities
#
# IMPORTANT:
# Some sectors like banks may NOT provide:
# - Current Assets
# - Current Liabilities
#
# In such cases:
# Return N/A safely instead of crashing
# =========================================================

# ---------------------------------------------------------
# Import formatter function
# ---------------------------------------------------------
from formatter_service import (
    format_large_number
)


# =========================================================
# GET CA TO CL RATIO
# =========================================================
def get_ca_cl_ratio(balance_sheet):

    try:

        # =================================================
        # POSSIBLE LABELS
        # =================================================

        # -------------------------------------------------
        # Current Assets labels
        # -------------------------------------------------
        current_assets_labels = [

            "Current Assets",

            "Total Current Assets"
        ]

        # -------------------------------------------------
        # Current Liabilities labels
        # -------------------------------------------------
        current_liabilities_labels = [

            "Current Liabilities",

            "Total Current Liabilities"
        ]

        # =================================================
        # FIND CURRENT ASSETS
        # =================================================
        current_assets = None

        for label in current_assets_labels:

            if label in balance_sheet.index:

                current_assets = (

                    balance_sheet
                    .loc[label]
                    .iloc[0]
                )

                break

        # =================================================
        # FIND CURRENT LIABILITIES
        # =================================================
        current_liabilities = None

        for label in current_liabilities_labels:

            if label in balance_sheet.index:

                current_liabilities = (

                    balance_sheet
                    .loc[label]
                    .iloc[0]
                )

                break

        # =================================================
        # VALIDATE VALUES
        # =================================================
        if (

            current_assets is None

            or

            current_liabilities is None
        ):

            return {

                # Raw values
                "current_assets_raw":
                None,

                "current_liabilities_raw":
                None,

                # Formatted values
                "current_assets":
                "N/A",

                "current_liabilities":
                "N/A",

                # Final ratio
                "ca_cl_ratio":
                "N/A"
            }

        # =================================================
        # PREVENT DIVIDE-BY-ZERO
        # =================================================
        if current_liabilities == 0:

            ratio = 0

        else:

            ratio = (

                current_assets
                / current_liabilities
            )

        # =================================================
        # RETURN FORMATTED RESULTS
        # =================================================
        return {

            # ---------------------------------------------
            # Raw values
            # ---------------------------------------------
            "current_assets_raw":
            current_assets,

            "current_liabilities_raw":
            current_liabilities,

            # ---------------------------------------------
            # Formatted values
            # ---------------------------------------------
            "current_assets":
            format_large_number(
                current_assets
            ),

            "current_liabilities":
            format_large_number(
                current_liabilities
            ),

            # ---------------------------------------------
            # Final ratio
            # ---------------------------------------------
            "ca_cl_ratio":
            round(
                ratio,
                2
            )
        }

    # =====================================================
    # FALLBACK ERROR HANDLING
    # =====================================================
    except Exception:

        return {

            # Raw values
            "current_assets_raw":
            None,

            "current_liabilities_raw":
            None,

            # Formatted values
            "current_assets":
            "N/A",

            "current_liabilities":
            "N/A",

            # Final ratio
            "ca_cl_ratio":
            "N/A"
        }