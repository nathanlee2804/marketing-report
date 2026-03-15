"""Daily Report - Marketing Cost vs Revenue for Mobile Apps.

Entry point for fetching Google Ads cost and AdMob revenue,
then writing a consolidated report to Google Sheets.
"""

import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .admob_client import fetch_all_admob_revenue
from .currency_converter import get_display_rate
from .google_ads_client import fetch_all_app_costs
from .report_builder import build_report
from .sheets_writer import verify_previous_day, write_report
from .telegram_bot import send_daily_report

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def load_config(config_path: str | None = None) -> dict:
    """Load apps configuration from YAML file."""
    if config_path is None:
        config_path = str(
            Path(__file__).parent.parent / "config" / "apps_config.yaml"
        )
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def run(report_date: date | None = None, send_telegram: bool = False) -> None:
    """Run the daily report pipeline.

    Args:
        report_date: Date to generate report for. Defaults to today.
        send_telegram: If True, send report to Telegram after writing to Sheets.
    """
    if report_date is None:
        report_date = date.today()

    logger.info("=" * 60)
    logger.info("Starting Daily Report for %s", report_date)
    logger.info("=" * 60)

    # Load config
    config = load_config()
    admob_accounts = config.get("admob_accounts", [])
    admob_names = [a["name"] for a in admob_accounts]

    logger.info(
        "Config: %d apps, %d AdMob accounts",
        len(config.get("apps", [])),
        len(admob_accounts),
    )

    # Step 1: Fetch Google Ads cost (VND)
    logger.info("--- Fetching Google Ads costs ---")
    try:
        app_costs_vnd = fetch_all_app_costs(config, report_date)
    except Exception as e:
        logger.error("Failed to fetch Google Ads costs: %s", e)
        app_costs_vnd = {app["name"]: 0.0 for app in config.get("apps", [])}

    # Step 2: Fetch AdMob revenue (USD)
    logger.info("--- Fetching AdMob revenue ---")
    try:
        app_revenues = fetch_all_admob_revenue(config, report_date)
    except Exception as e:
        logger.error("Failed to fetch AdMob revenue: %s", e)
        app_revenues = {
            app["name"]: {name: 0.0 for name in admob_names}
            for app in config.get("apps", [])
        }

    # Step 3: Build report (convert VND cost -> USD, calculate profit/ROI)
    logger.info("--- Building report ---")
    exchange_rate = get_display_rate()
    logger.info("Exchange rate: 1 USD = %.0f VND", exchange_rate)

    daily_report = build_report(
        report_date, app_costs_vnd, app_revenues, admob_names
    )

    # Step 4: Verify previous day data
    logger.info("--- Verifying previous day data ---")
    try:
        verify_result = verify_previous_day(daily_report, report_date)
        for key, info in verify_result.items():
            if info.get("status") == "missing":
                logger.warning(
                    "Previous day %s has NO data in sheet - consider backfilling",
                    info.get("date"),
                )
            elif info.get("status") == "ok":
                logger.info(
                    "Previous day %s: %d rows found in sheet - OK",
                    info.get("date"),
                    info.get("count", 0),
                )
    except Exception as e:
        logger.warning("Failed to verify previous day: %s", e)

    # Step 5: Write to Google Sheets
    logger.info("--- Writing to Google Sheets ---")
    try:
        sheet_url = write_report(daily_report, admob_names)
        logger.info("Report URL: %s", sheet_url)
    except Exception as e:
        logger.error("Failed to write to Google Sheets: %s", e)
        raise

    # Step 6: Send Telegram report (optional)
    if send_telegram:
        logger.info("--- Sending Telegram report ---")
        try:
            send_daily_report(report_date)
        except Exception as e:
            logger.error("Failed to send Telegram report: %s", e)

    # Summary
    logger.info("=" * 60)
    logger.info("REPORT SUMMARY for %s", report_date)
    logger.info("  Total Cost:    $%.4f USD", daily_report.total_cost_usd)
    logger.info(
        "  Total Revenue: $%.4f USD", daily_report.total_revenue_usd
    )
    logger.info(
        "  Total Profit:  $%.4f USD", daily_report.total_profit_usd
    )
    logger.info("  Exchange Rate: 1 USD = %.0f VND", exchange_rate)
    logger.info("=" * 60)

    for app in daily_report.app_reports:
        logger.info(
            "  %-25s | Cost: $%.4f | Revenue: $%.4f | Profit: $%.4f | ROI: %.1f%%",
            app.app_name,
            app.cost_usd,
            app.total_revenue_usd,
            app.profit_usd,
            app.roi_percent,
        )


def main() -> None:
    """CLI entry point."""
    load_dotenv()

    report_date = None
    send_telegram = "--telegram" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--telegram"]

    if args:
        try:
            report_date = date.fromisoformat(args[0])
        except ValueError:
            logger.error(
                "Invalid date format: %s. Use YYYY-MM-DD.", args[0]
            )
            sys.exit(1)

    try:
        run(report_date, send_telegram=send_telegram)
    except Exception as e:
        logger.error("Report failed: %s", e, exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
