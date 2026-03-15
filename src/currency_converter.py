"""Currency converter - Convert VND to USD using free exchange rate API."""

import logging
import os
from functools import lru_cache

import requests

logger = logging.getLogger(__name__)

# Free exchange rate APIs (fallback chain)
EXCHANGERATE_API_URL = "https://open.er-api.com/v6/latest/USD"
FALLBACK_API_URL = "https://api.exchangerate-api.com/v4/latest/USD"


@lru_cache(maxsize=1)
def _fetch_usd_rates() -> dict[str, float]:
    """Fetch all exchange rates relative to USD.

    Returns:
        Dict of currency_code -> units_per_usd (e.g., {"VND": 26000, "JPY": 150}).
    """
    api_key = os.environ.get("EXCHANGE_RATE_API_KEY")

    urls = []
    if api_key:
        urls.append(
            f"https://v6.exchangerate-api.com/v6/{api_key}/latest/USD"
        )
    urls.extend([EXCHANGERATE_API_URL, FALLBACK_API_URL])

    for url in urls:
        try:
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            data = response.json()
            rates = data.get("rates", {})
            if rates:
                logger.info("Fetched exchange rates for %d currencies", len(rates))
                return rates
        except Exception as e:
            logger.warning("Failed to fetch rates from %s: %s", url, e)
            continue

    logger.warning("All exchange rate APIs failed. Using fallback rates.")
    return {"VND": 25_000, "JPY": 150, "USD": 1}


def get_vnd_to_usd_rate() -> float:
    """Fetch current VND to USD exchange rate.

    Returns:
        Exchange rate (1 VND = X USD).
    """
    rates = _fetch_usd_rates()
    vnd_per_usd = rates.get("VND", 25_000)
    rate = 1.0 / vnd_per_usd
    logger.info(
        "Exchange rate: 1 VND = %.10f USD (1 USD = %.0f VND)",
        rate,
        vnd_per_usd,
    )
    return rate


def convert_to_usd(amount: float, currency: str) -> float:
    """Convert any currency amount to USD.

    Args:
        amount: Amount in source currency.
        currency: ISO currency code (e.g., "VND", "JPY", "USD").

    Returns:
        Amount in USD.
    """
    if currency == "USD":
        return amount
    rates = _fetch_usd_rates()
    rate = rates.get(currency)
    if not rate or rate <= 0:
        logger.error("No exchange rate found for %s, returning 0", currency)
        return 0.0
    return amount / rate


def vnd_to_usd(amount_vnd: float) -> float:
    """Convert VND amount to USD."""
    return convert_to_usd(amount_vnd, "VND")


def get_display_rate() -> float:
    """Get the VND per USD rate for display purposes.

    Returns:
        How many VND per 1 USD.
    """
    rate = get_vnd_to_usd_rate()
    return 1.0 / rate if rate > 0 else 0.0
