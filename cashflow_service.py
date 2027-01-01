"""Available annual provider FCF values; incomplete history never fails a row."""
import math
import pandas as pd
from formatter_service import format_large_number


def get_free_cashflow_trend(cashflow):
    result={'fcf_trend':'N/A','fcf_note':''}
    for i in range(1,4):
        result.update({f'fcf_year_label_{i}':'N/A',f'fcf_year_{i}_raw':None,f'fcf_year_{i}':'N/A'})
    observations=[]
    try:
        if cashflow is not None and not cashflow.empty and cashflow.index.is_unique and 'Free Cash Flow' in cashflow.index:
            dates=pd.DatetimeIndex(pd.to_datetime(cashflow.columns,errors='coerce'))
            if not dates.isna().any() and dates.is_unique:
                columns=sorted(zip(dates,cashflow.columns),key=lambda p:p[0],reverse=True)[:3]
                for i,(end,column) in enumerate(columns,1):
                    raw=cashflow.loc['Free Cash Flow',column]
                    try:
                        value=float(raw)
                        if not math.isfinite(value):value=None
                    except (TypeError,ValueError):value=None
                    result.update({f'fcf_year_label_{i}':end.year,f'fcf_year_{i}_raw':value,
                                   f'fcf_year_{i}':format_large_number(value)})
                    observations.append((end,value))
    except Exception:
        observations=[]
    if len(observations)==3 and all(v is not None for _,v in observations):
        gaps=[(observations[i][0]-observations[i+1][0]).days for i in range(2)]
        if all(350<=gap<=380 for gap in gaps):
            latest,previous,earlier=[v for _,v in observations]
            result['fcf_trend']='GOOD' if latest>previous or previous>earlier else 'NOT IDEAL'
            return result
    available=sum(v is not None for _,v in observations)
    result['fcf_note']=f'Only {available} usable annual free-cash-flow observations are available. The trend needs three consecutive financial years.'
    return result
