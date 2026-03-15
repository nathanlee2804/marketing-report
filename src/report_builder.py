"""Report builder - Merge cost and revenue data, calculate profit/ROI."""

import logging
from dataclasses import dataclass, field
from datetime import date

from .currency_converter import get_display_rate, vnd_to_usd

logger = logging.getLogger(__name__)


@dataclass
class AppReport:
    date: str
    app_name: str
    cost_vnd: float
    cost_usd: float
    admob_revenues: dict[str, float] = field(default_factory=dict)
    total_revenue_usd: float = 0.0
    profit_usd: float = 0.0
    roi_percent: float = 0.0


@dataclass
class DailyReport:
    date: str
    app_reports: list[AppReport]
    exchange_rate_vnd_per_usd: float
    total_cost_usd: float = 0.0
    total_revenue_usd: float = 0.0
    total_profit_usd: float = 0.0


def build_report(
    report_date: date,
    app_costs_vnd: dict[str, float],
    app_admob_revenues: dict[str, dict[str, float]],
    admob_account_names: list[str],
) -> DailyReport:
    """Build daily report by merging cost and revenue data.

    Args:
        report_date: Report date.
        app_costs_vnd: {app_name: cost_in_vnd}.
        app_admob_revenues: {app_name: {admob_name: revenue_usd}}.
        admob_account_names: Ordered list of AdMob account names.

    Returns:
        DailyReport with all calculations.
    """
    date_str = report_date.strftime("%Y-%m-%d")
    exchange_rate = get_display_rate()

    app_reports = []
    total_cost = 0.0
    total_revenue = 0.0

    all_app_names = sorted(
        set(list(app_costs_vnd.keys()) + list(app_admob_revenues.keys()))
    )

    for app_name in all_app_names:
        cost_vnd = app_costs_vnd.get(app_name, 0.0)
        cost_usd = vnd_to_usd(cost_vnd)

        admob_revenues = {}
        for account_name in admob_account_names:
            admob_revenues[account_name] = (
                app_admob_revenues.get(app_name, {}).get(account_name, 0.0)
            )

        revenue_usd = sum(admob_revenues.values())
        profit = revenue_usd - cost_usd
        roi = (profit / cost_usd * 100) if cost_usd > 0 else 0.0

        report = AppReport(
            date=date_str,
            app_name=app_name,
            cost_vnd=cost_vnd,
            cost_usd=cost_usd,
            admob_revenues=admob_revenues,
            total_revenue_usd=revenue_usd,
            profit_usd=profit,
            roi_percent=roi,
        )
        app_reports.append(report)

        total_cost += cost_usd
        total_revenue += revenue_usd

    daily_report = DailyReport(
        date=date_str,
        app_reports=app_reports,
        exchange_rate_vnd_per_usd=exchange_rate,
        total_cost_usd=total_cost,
        total_revenue_usd=total_revenue,
        total_profit_usd=total_revenue - total_cost,
    )

    logger.info(
        "Report %s: %d apps, cost=$%.2f, revenue=$%.2f, profit=$%.2f",
        date_str,
        len(app_reports),
        total_cost,
        total_revenue,
        daily_report.total_profit_usd,
    )

    return daily_report
