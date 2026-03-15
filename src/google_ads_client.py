"""Google Ads API client - Fetch daily campaign cost from MCC.

Matches campaigns to apps using campaign.app_campaign_setting.app_id (package name).
This is more reliable than campaign name matching or label queries (labels are
created at MCC level and not accessible via child account API queries).
"""

import logging
import os
from dataclasses import dataclass
from datetime import date

from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException

logger = logging.getLogger(__name__)


@dataclass
class AppCost:
    app_name: str
    cost_vnd: float
    impressions: int
    clicks: int
    conversions: float


def _build_client() -> GoogleAdsClient:
    """Build Google Ads client from environment variables."""
    credentials = {
        "developer_token": os.environ["GOOGLE_ADS_DEVELOPER_TOKEN"],
        "client_id": os.environ["GOOGLE_ADS_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_ADS_CLIENT_SECRET"],
        "refresh_token": os.environ["GOOGLE_ADS_REFRESH_TOKEN"],
        "login_customer_id": os.environ["GOOGLE_ADS_LOGIN_CUSTOMER_ID"].replace("-", ""),
        "use_proto_plus": True,
    }
    return GoogleAdsClient.load_from_dict(credentials)


def _get_child_accounts(client: GoogleAdsClient, mcc_id: str) -> list[str]:
    """Get all child account IDs under MCC."""
    ga_service = client.get_service("GoogleAdsService")
    query = (
        "SELECT customer_client.id, customer_client.descriptive_name, "
        "customer_client.manager "
        "FROM customer_client "
        "WHERE customer_client.manager = FALSE "
        "AND customer_client.status = 'ENABLED'"
    )
    clean_mcc = mcc_id.replace("-", "")
    response = ga_service.search(customer_id=clean_mcc, query=query)

    child_ids = []
    for row in response:
        child_id = str(row.customer_client.id)
        child_ids.append(child_id)
        logger.info(
            "Found child account: %s (%s)",
            child_id,
            row.customer_client.descriptive_name,
        )
    return child_ids


def _build_package_lookup(apps: list[dict]) -> dict[str, str]:
    """Build mapping of package_name -> app_name from config."""
    lookup: dict[str, str] = {}
    for app in apps:
        lookup[app["package"]] = app["name"]
    return lookup


def _fetch_costs_by_app_id(
    client: GoogleAdsClient,
    customer_id: str,
    report_date: date,
    package_lookup: dict[str, str],
) -> dict[str, AppCost]:
    """Fetch campaign costs, matching campaigns to apps by app_id (package name).

    Returns:
        Dict mapping app_name -> AppCost.
    """
    ga_service = client.get_service("GoogleAdsService")
    date_str = report_date.strftime("%Y-%m-%d")

    query = (
        "SELECT campaign.id, campaign.name, "
        "campaign.app_campaign_setting.app_id, "
        "metrics.cost_micros, metrics.impressions, "
        "metrics.clicks, metrics.conversions "
        "FROM campaign "
        f"WHERE segments.date = '{date_str}' "
        "AND campaign.status != 'REMOVED' "
        "AND metrics.cost_micros > 0"
    )

    results: dict[str, AppCost] = {}
    try:
        response = ga_service.search_stream(
            customer_id=customer_id, query=query
        )
        for batch in response:
            for row in batch.results:
                app_id = row.campaign.app_campaign_setting.app_id
                if not app_id:
                    logger.debug(
                        "Campaign '%s' has no app_id, skipping",
                        row.campaign.name,
                    )
                    continue

                app_name = package_lookup.get(app_id)
                if not app_name:
                    logger.debug(
                        "Campaign '%s' app_id '%s' not in config, skipping",
                        row.campaign.name,
                        app_id,
                    )
                    continue

                cost_vnd = row.metrics.cost_micros / 1_000_000

                if app_name in results:
                    app = results[app_name]
                    app.cost_vnd += cost_vnd
                    app.impressions += row.metrics.impressions
                    app.clicks += row.metrics.clicks
                    app.conversions += row.metrics.conversions
                else:
                    results[app_name] = AppCost(
                        app_name=app_name,
                        cost_vnd=cost_vnd,
                        impressions=row.metrics.impressions,
                        clicks=row.metrics.clicks,
                        conversions=row.metrics.conversions,
                    )
    except GoogleAdsException as ex:
        logger.error(
            "Google Ads API error for account %s: %s",
            customer_id,
            ex.failure.errors[0].message,
        )
        raise

    return results


def fetch_all_app_costs(
    config: dict, report_date: date
) -> dict[str, float]:
    """Fetch cost for all apps across all accounts under MCC.

    Scans all child accounts, matches campaigns to apps by package name
    (app_campaign_setting.app_id), and sums costs per app.

    Args:
        config: Parsed apps_config.yaml.
        report_date: Date to fetch data for.

    Returns:
        Dict mapping app_name -> total cost in VND.
    """
    mcc_id = config["google_ads"]["mcc_id"]
    apps = config.get("apps", [])
    package_lookup = _build_package_lookup(apps)
    client = _build_client()

    # Get all child accounts
    child_accounts = _get_child_accounts(client, mcc_id)
    logger.info("Found %d child accounts under MCC %s", len(child_accounts), mcc_id)

    # Aggregate costs across all accounts
    all_costs: dict[str, float] = {}

    for account_id in child_accounts:
        try:
            account_costs = _fetch_costs_by_app_id(
                client, account_id, report_date, package_lookup
            )
            for app_name, app_cost in account_costs.items():
                if app_name in all_costs:
                    all_costs[app_name] += app_cost.cost_vnd
                else:
                    all_costs[app_name] = app_cost.cost_vnd
                logger.info(
                    "Account %s | App '%s': cost = %.2f VND",
                    account_id,
                    app_name,
                    app_cost.cost_vnd,
                )
        except Exception as e:
            logger.error("Failed to fetch costs from account %s: %s", account_id, e)

    logger.info("Total: %d apps with costs for %s", len(all_costs), report_date)
    return all_costs
