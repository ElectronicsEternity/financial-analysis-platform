"""Marketstack v2 latest price and rolling high from matched trading data."""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path
import json
import logging
import math
import os
import tempfile

import requests
from dotenv import dotenv_values
from filelock import FileLock, Timeout

from symbols import normalize_symbol
from yahoo_transport import ca_bundle


BASE_URL = "https://api.marketstack.com/v2"
INTRADAY_CACHE_AGE = timedelta(hours=1)
QUOTA_RECHECK_AGE = timedelta(hours=1)
LOGGER = logging.getLogger(__name__)


class MarketstackDataError(RuntimeError):
    """Marketstack did not return a usable quote and price history."""


class MarketstackQuotaError(MarketstackDataError):
    """Marketstack has reported an exhausted usage quota."""

    def __init__(self, retry_after=None):
        super().__init__("Marketstack usage quota is exhausted.")
        self.retry_after = retry_after


def _api_key():
    key = os.getenv("MARKETSTACK_API_KEY", "").strip()
    if key:
        return key
    env_file = os.getenv("MARKETSTACK_ENV_FILE", "").strip()
    if env_file:
        return (dotenv_values(env_file, interpolate=False).get("MARKETSTACK_API_KEY") or "").strip()
    return ""


def _get_json(path, parameters, api_key):
    try:
        response = requests.get(
            f"{BASE_URL}/{path}", params={"access_key": api_key, **parameters},
            timeout=12, verify=ca_bundle(), allow_redirects=False,
        )
        payload = response.json()
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict):
            error_type = error.get("type") or error.get("code")
            if error_type in (
                "usage_limit_reached", "monthly_usage_limit_reached",
                "daily_usage_limit_reached", "fair_use_limit_reached",
            ) or (response.status_code == 429 and error_type in (104, "104")):
                raise MarketstackQuotaError(response.headers.get("Retry-After"))
        response.raise_for_status()
    except (requests.RequestException, OSError, ValueError):
        # Exception messages may contain the API key in the request URL.
        raise MarketstackDataError("Marketstack request failed.") from None
    if not isinstance(payload, dict) or payload.get("error"):
        raise MarketstackDataError("Marketstack did not return trading data.")
    return payload


def _positive(value):
    try:
        amount = float(str(value))
    except (ValueError, TypeError):
        return None
    return amount if math.isfinite(amount) and amount > 0 else None


def _timestamp(value):
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _dated_rows(payload, symbol, start, end):
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise MarketstackDataError("Marketstack returned invalid trading data.")
    pagination = payload.get("pagination") or {}
    total = pagination.get("total") if isinstance(pagination, dict) else None
    if type(total) is int and total > len(rows):
        raise MarketstackDataError("Marketstack returned incomplete trading data.")

    dated = []
    for row in rows:
        if not isinstance(row, dict) or str(row.get("symbol", "")).upper().replace(".", "-") != symbol:
            continue
        stamp = _timestamp(row.get("date"))
        if stamp is not None and start <= stamp <= end:
            dated.append((stamp, row))
    return sorted(dated, key=lambda item: item[0], reverse=True)


def _fresh_cache_entry(path, endpoint, now, max_age, anchor):
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        fetched_at = _timestamp(entry["fetched_at"])
        if fetched_at is None or not timedelta(0) <= now - fetched_at < max_age:
            return None
        if entry["anchor"] != anchor:
            return None

        quote = entry["quote"]
        if quote is None and endpoint == "intraday":
            return entry
        price, high = quote["current_price"], quote["high_52week"]
        stamp = _timestamp(quote["date"])
        if (type(price) in (int, float) and type(high) in (int, float)
                and _positive(price) and _positive(high) and high >= price
                and stamp is not None and stamp <= now
                and isinstance(quote["currency"], str) and quote["currency"]):
            return entry
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def _store_cache_entry(path, entry):
    descriptor, name = tempfile.mkstemp(prefix=".quote-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(entry, stream, allow_nan=False)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _cache_directory():
    data_root = Path(os.getenv("FINANCIAL_DATA_DIR") or Path(__file__).resolve().parent / "data")
    return data_root / "marketstack" / "quotes-v1"


def _quota_retry_time(retry_after, now):
    if retry_after:
        try:
            return now + timedelta(seconds=max(1, int(retry_after)))
        except (ValueError, OverflowError):
            try:
                return max(now + timedelta(seconds=1), parsedate_to_datetime(retry_after).astimezone(timezone.utc))
            except (ValueError, OverflowError, TypeError):
                pass
    return now + QUOTA_RECHECK_AGE


def _request_market_data(endpoint, parameters, api_key, now):
    key_id = sha256(api_key.encode("utf-8")).hexdigest()
    quota_path = _cache_directory() / f"quota-{key_id}.json"
    try:
        retry_at = _timestamp(json.loads(quota_path.read_text(encoding="utf-8"))["retry_at"])
    except (OSError, ValueError, TypeError, KeyError):
        retry_at = None
    if retry_at is not None and now < retry_at:
        raise MarketstackQuotaError()

    try:
        return _get_json(endpoint, parameters, api_key)
    except MarketstackQuotaError as error:
        try:
            _store_cache_entry(quota_path, {"retry_at": _quota_retry_time(error.retry_after, now).isoformat()})
        except OSError:
            LOGGER.warning("Could not save the Marketstack quota retry time.")
        raise


def _cached_quote(symbol, endpoint, now, live, max_age, anchor, fetch):
    directory = _cache_directory()
    symbol_key = sha256(symbol.encode("utf-8")).hexdigest()
    path = directory / f"{symbol_key}-{endpoint}.json"
    lock = FileLock(str(path) + ".lock")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        lock.acquire(timeout=20)
    except Timeout:
        raise MarketstackDataError("A Marketstack refresh is already in progress.") from None
    except OSError:
        LOGGER.warning("Marketstack quote cache is unavailable.")
        return fetch()

    try:
        cache_time = datetime.now(timezone.utc) if live else now
        entry = _fresh_cache_entry(path, endpoint, cache_time, max_age, anchor)
        if entry is not None:
            return entry["quote"]
        quote = fetch()
        try:
            _store_cache_entry(path, {
                "symbol": symbol, "fetched_at": cache_time.isoformat(), "anchor": anchor, "quote": quote,
            })
        except OSError:
            LOGGER.warning("Could not save Marketstack quote data.")
        return quote
    finally:
        lock.release()


def _intraday_quote(symbol, start, now, api_key):
    payload = _request_market_data("intraday", {
        "symbols": symbol, "date_from": start.isoformat(), "date_to": now.isoformat(),
        "after_hours": "false", "sort": "DESC", "limit": 1000,
    }, api_key, now)
    bars = _dated_rows(payload, symbol, start, now)
    for stamp, row in bars:
        price = _positive(row.get("last")) or _positive(row.get("marketstack_last")) or _positive(row.get("close"))
        if price is not None:
            highest = max(price, *(_positive(bar.get("high")) or 0 for _, bar in bars))
            return dict(current_price=price, high_52week=highest, currency="USD",
                        date=stamp.isoformat(timespec="seconds"))
    return None


def _daily_quote(symbol, now, api_key):
    start = (now - timedelta(weeks=52)).replace(hour=0, minute=0, second=0, microsecond=0)
    payload = _request_market_data("eod", {
        "symbols": symbol, "date_from": start.date().isoformat(), "date_to": now.date().isoformat(),
        "sort": "DESC", "limit": 1000,
    }, api_key, now)
    eod = _dated_rows(payload, symbol, start, now)
    currencies = {row["price_currency"] for _, row in eod if isinstance(row.get("price_currency"), str) and row["price_currency"]}
    exchanges = {row.get("exchange") for _, row in eod}
    if len(currencies) != 1 or len(exchanges) != 1 or len({stamp.date() for stamp, _ in eod}) != len(eod):
        raise MarketstackDataError("Marketstack did not return one unambiguous daily listing.")
    currency = currencies.pop()
    latest_stamp, latest = eod[0]
    price = _positive(latest.get("close"))
    if price is None:
        raise MarketstackDataError("Marketstack did not return a usable latest close.")

    # Convert raw historical highs to the latest share basis. Dividend-adjusted
    # prices are a different measure and should not enter this comparison.
    highest = price
    share_factor = 1.0
    for _, row in eod:
        daily_high = _positive(row.get("high"))
        split = _positive(row.get("split_factor"))
        if daily_high is None or split is None:
            raise MarketstackDataError("Marketstack returned incomplete highs or split factors.")
        highest = max(highest, daily_high / share_factor)
        share_factor *= split
        if not math.isfinite(highest) or not math.isfinite(share_factor) or share_factor <= 0:
            raise MarketstackDataError("Marketstack returned invalid split-adjusted prices.")

    return dict(current_price=price, high_52week=highest, currency=currency,
                date=latest_stamp.date().isoformat())


def get_market_quote(ticker_symbol, now=None):
    """Reuse each symbol's daily baseline and newer intraday quote across analyses."""
    api_key = _api_key()
    if not api_key:
        return None

    live = now is None
    now = now or datetime.now(timezone.utc)
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    symbol = normalize_symbol(ticker_symbol).replace(".", "-")
    daily = _cached_quote(
        symbol, "eod", now, live, timedelta(days=1), now.date().isoformat(),
        lambda: _daily_quote(symbol, now, api_key),
    )
    next_session = _timestamp(daily["date"]) + timedelta(days=1)
    if daily["currency"] == "USD" and next_session <= now:
        try:
            intraday = _cached_quote(
                symbol, "intraday", now, live, INTRADAY_CACHE_AGE, next_session.date().isoformat(),
                lambda: _intraday_quote(symbol, next_session, now, api_key),
            )
        except MarketstackDataError:
            intraday = None
        if intraday is not None:
            return dict(intraday, high_52week=max(daily["high_52week"], intraday["high_52week"]),
                        source="Marketstack intraday", is_eod=False)

    return dict(daily, source="Marketstack end-of-day", is_eod=True)
