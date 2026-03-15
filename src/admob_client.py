"""AdMob API client - Fetch daily revenue per app from multiple AdMob accounts."""

import base64
import json
import logging
import os
from dataclasses import dataclass
from datetime import date

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)

ADMOB_API_VERSION = "v1"
SCOPES = ["https://www.googleapis.com/auth/admob.report"]


@dataclass
class AppRevenue:
    account_name: str
    app_id: str
    app_name: str
    estimated_earnings_usd: float
    impressions: int
    clicks: int
    date: str


def _build_credentials(env_key: str) -> Credentials:
    """Build OAuth2 credentials from base64-encoded JSON in env var."""
    encoded = os.environ.get(env_key)
    if not encoded:
        raise ValueError(f"Missing environment variable: {env_key}")

    creds_json = json.loads(base64.b64decode(encoded))
    return Credentials(
        token=creds_json.get("token"),
        refresh_token=creds_json["refresh_token"],
        token_uri=creds_json.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=creds_json["client_id"],
        client_secret=creds_json["client_secret"],
        scopes=SCOPES,
    )


def _build_date_range(report_date: date) -> dict:
    """Build AdMob API date range for a single day."""
    return {
        "startDate": {
            "year": report_date.year,
            "month": report_date.month,
            "day": report_date.day,
        },
        "endDate": {
            "year": report_date.year,
            "month": report_date.month,
            "day": report_date.day,
        },
    }


def fetch_account_revenue(
    account_config: dict,
    report_date: date,
) -> list[AppRevenue]:
    """Fetch daily revenue grouped by app for a single AdMob account.

    Args:
        account_config: Account config dict with name, publisher_id, env_key.
        report_date: Date to fetch data for.

    Returns:
        List of AppRevenue (one per app in this account).
    """
    account_name = account_config["name"]
    publisher_id = account_config["publisher_id"]
    env_key = account_config["env_key"]

    credentials = _build_credentials(env_key)
    service = build("admob", ADMOB_API_VERSION, credentials=credentials)

    report_spec = {
        "dateRange": _build_date_range(report_date),
        "dimensions": ["APP", "DATE"],
        "metrics": [
            "ESTIMATED_EARNINGS",
            "IMPRESSIONS",
            "CLICKS",
        ],
        "localizationSettings": {
            "currencyCode": "USD",
        },
    }

    request_body = {"reportSpec": report_spec}
    parent = f"accounts/{publisher_id}"

    results = []
    try:
        response = (
            service.accounts()
            .networkReport()
            .generate(parent=parent, body=request_body)
            .execute()
        )

        for row in response:
            if "row" not in row:
                continue

            row_data = row["row"]
            dimension_values = row_data.get("dimensionValues", {})
            metric_values = row_data.get("metricValues", {})

            app_id = dimension_values.get("APP", {}).get("value", "unknown")
            date_val = dimension_values.get("DATE", {}).get("value", "")

            earnings_micros = int(
                metric_values.get("ESTIMATED_EARNINGS", {}).get("microsValue", 0)
            )
            impressions = int(
                metric_values.get("IMPRESSIONS", {}).get("integerValue", 0)
            )
            clicks = int(
                metric_values.get("CLICKS", {}).get("integerValue", 0)
            )

            results.append(
                AppRevenue(
                    account_name=account_name,
                    app_id=app_id,
                    app_name="",  # Will be mapped later from config
                    estimated_earnings_usd=earnings_micros / 1_000_000,
                    impressions=impressions,
                    clicks=clicks,
                    date=date_val,
                )
            )
    except Exception as e:
        logger.error("AdMob API error for account '%s': %s", account_name, e)
        raise

    logger.info(
        "Fetched revenue for %d apps from '%s' for %s",
        len(results),
        account_name,
        report_date,
    )
    return results


def fetch_all_admob_revenue(
    config: dict, report_date: date
) -> dict[str, dict[str, float]]:
    """Fetch revenue for all apps from all AdMob accounts.

    Args:
        config: Parsed apps_config.yaml.
        report_date: Date to fetch data for.

    Returns:
        Nested dict: {app_name: {admob_account_name: revenue_usd}}.
    """
    admob_accounts = config.get("admob_accounts", [])
    apps = config.get("apps", [])

    # Build mapping: admob_app_id -> app_name
    app_id_to_name: dict[str, str] = {}
    for app in apps:
        for account_name, app_id in app.get("admob_app_ids", {}).items():
            app_id_to_name[app_id] = app["name"]

    # Result: {app_name: {admob_name: revenue}}
    result: dict[str, dict[str, float]] = {app["name"]: {} for app in apps}

    for account in admob_accounts:
        account_name = account["name"]
        try:
            revenues = fetch_account_revenue(account, report_date)

            for rev in revenues:
                app_name = app_id_to_name.get(rev.app_id)
                if app_name:
                    current = result.get(app_name, {}).get(account_name, 0.0)
                    result.setdefault(app_name, {})[account_name] = (
                        current + rev.estimated_earnings_usd
                    )
                    logger.info(
                        "  %s | %s: $%.4f",
                        account_name,
                        app_name,
                        rev.estimated_earnings_usd,
                    )
                else:
                    logger.debug(
                        "Unmapped app_id '%s' in account '%s'",
                        rev.app_id,
                        account_name,
                    )

        except Exception as e:
            logger.error("Failed to fetch revenue from '%s': %s", account_name, e)

    return result
