"""Telegram bot - Send daily marketing report to a Telegram group.

Reads data from Google Sheets (columns B, D, F, G, H, I) for multiple days,
calculates % change, 7-day profit trend, and sends a formatted table
via Telegram Bot API with color indicators.
"""

import logging
import os
from datetime import date, timedelta

import requests

from .sheets_writer import SHEET_NAME, _find_rows_for_date, _format_day, _get_client

logger = logging.getLogger(__name__)


def _read_day_data(
    all_data: list[list[str]], day_str: str
) -> list[dict]:
    """Read report data for a specific day from sheet data.

    Returns list of dicts with keys: app_name, cost_usd, revenue_usd, profit_usd, roas.
    """
    rows = []
    for row in all_data[1:]:
        if len(row) >= 9 and row[1] == day_str:
            try:
                cost_usd = _parse_number(row[5])     # Column F
                revenue_usd = _parse_number(row[6])   # Column G
                profit_usd = _parse_number(row[7])     # Column H
                roas = _parse_number(row[8])           # Column I
            except (ValueError, IndexError):
                cost_usd = revenue_usd = profit_usd = roas = 0.0

            rows.append({
                "app_name": row[3],       # Column D
                "cost_usd": cost_usd,
                "revenue_usd": revenue_usd,
                "profit_usd": profit_usd,
                "roas": roas,
            })
    return rows


def _parse_number(value: str) -> float:
    """Parse a number string, handling commas and special chars."""
    if not value or value.strip() in ("", "-", "#REF!", "#VALUE!", "#N/A"):
        return 0.0
    cleaned = value.replace(",", "").replace("$", "").replace("%", "").strip()
    return float(cleaned)


def _pct_change(current: float, previous: float) -> str:
    """Calculate percentage change and return formatted string."""
    if previous == 0:
        if current == 0:
            return "0%"
        return "+∞" if current > 0 else "-∞"
    change = (current - previous) / abs(previous) * 100
    sign = "+" if change >= 0 else ""
    return f"{sign}{change:.0f}%"


def _profit_dot(profit: float) -> str:
    """Return colored dot emoji based on profit value."""
    if profit > 0:
        return "🟢"
    if profit < 0:
        return "🔴"
    return "⚪"


def _get_7day_trend(
    all_data: list[list[str]], app_name: str, report_date: date
) -> str:
    """Get 7-day profit trend as colored dots for an app.

    Returns string of 7 dots (oldest to newest), e.g. '🟢🟢🔴🟢⚪🟢🟢'
    """
    dots = []
    for i in range(6, -1, -1):  # 6 days ago -> today
        d = report_date - timedelta(days=i)
        day_str = _format_day(d)
        profit = None
        for row in all_data[1:]:
            if len(row) >= 8 and row[1] == day_str and row[3] == app_name:
                profit = _parse_number(row[7])  # Column H
                break
        if profit is not None:
            dots.append(_profit_dot(profit))
        else:
            dots.append("⬜")  # No data
    return "".join(dots)


def _truncate_name(name: str, max_len: int = 14) -> str:
    """Truncate app name to fit table width."""
    if len(name) <= max_len:
        return name.ljust(max_len)
    return name[: max_len - 2] + ".."


def _format_usd(value: float, width: int = 6) -> str:
    """Format USD value compactly."""
    if abs(value) >= 100:
        return f"{value:.0f}"
    if abs(value) >= 10:
        return f"{value:.1f}"
    return f"{value:.2f}"


def _format_roas(roas: float) -> str:
    """Format ROAS - no negative values, show actual percentage."""
    if roas <= 0:
        return "0%"
    return f"{roas:.0f}%"


def build_telegram_message(report_date: date) -> str:
    """Build compact formatted report message from Google Sheets data."""
    spreadsheet_id = os.environ.get("SPREADSHEET_ID")
    if not spreadsheet_id:
        raise ValueError("Missing SPREADSHEET_ID environment variable")

    client = _get_client()
    spreadsheet = client.open_by_key(spreadsheet_id)
    worksheet = spreadsheet.worksheet(SHEET_NAME)
    all_data = worksheet.get_all_values()

    day_str = _format_day(report_date)
    prev_date = report_date - timedelta(days=1)
    prev_day_str = _format_day(prev_date)

    today_data = _read_day_data(all_data, day_str)
    prev_data = _read_day_data(all_data, prev_day_str)

    if not today_data:
        return f"⚠️ No data found for {report_date.strftime('%d/%m/%Y')}"

    prev_lookup = {d["app_name"]: d for d in prev_data}

    total_cost = sum(d["cost_usd"] for d in today_data)
    total_rev = sum(d["revenue_usd"] for d in today_data)
    total_profit = sum(d["profit_usd"] for d in today_data)
    total_roas = (total_rev / total_cost * 100) if total_cost > 0 else 0.0

    prev_total_cost = sum(d["cost_usd"] for d in prev_data)
    prev_total_rev = sum(d["revenue_usd"] for d in prev_data)
    prev_total_profit = sum(d["profit_usd"] for d in prev_data)
    prev_total_roas = (
        (prev_total_rev / prev_total_cost * 100) if prev_total_cost > 0 else 0.0
    )

    app_trends = {}
    for app in today_data:
        app_trends[app["app_name"]] = _get_7day_trend(
            all_data, app["app_name"], report_date
        )

    date_formatted = report_date.strftime("%d/%m/%Y")
    lines = [f"📊 <b>Report {date_formatted}</b>", "<pre>"]

    # Header
    lines.append(f"{'#':>2} {'App':<10} {'Cost':>5} {'Rev':>5} {'P/L':>6} {'ROAS':>4} L7D")

    # App rows - 1 line per app
    for idx, app in enumerate(today_data, 1):
        name = _truncate_name(app["app_name"], 10)
        cost = _format_usd(app["cost_usd"])
        rev = _format_usd(app["revenue_usd"])
        profit = _format_usd(app["profit_usd"])
        roas = _format_roas(app["roas"])
        trend = app_trends.get(app["app_name"], "")

        lines.append(
            f"{idx:>2} {name} {cost:>5} {rev:>5} {profit:>6} {roas:>4} {trend}"
        )

    # Total
    lines.append(f"{'':->42}")
    lines.append(
        f"   {'TOTAL':<10} {_format_usd(total_cost):>5} {_format_usd(total_rev):>5} "
        f"{_format_usd(total_profit):>6} {_format_roas(total_roas):>4}"
    )

    # % change summary vs previous day
    if prev_data:
        c_cost = _pct_change(total_cost, prev_total_cost)
        c_rev = _pct_change(total_rev, prev_total_rev)
        c_profit = _pct_change(total_profit, prev_total_profit)
        c_roas = _pct_change(total_roas, prev_total_roas)
        lines.append(
            f"   {'%chg':<10} {c_cost:>5} {c_rev:>5} {c_profit:>6} {c_roas:>4}"
        )

    lines.append("</pre>")

    return "\n".join(lines)


def _get_all_sheet_data() -> list[list[str]]:
    """Fetch all data from the report sheet."""
    spreadsheet_id = os.environ.get("SPREADSHEET_ID")
    if not spreadsheet_id:
        raise ValueError("Missing SPREADSHEET_ID environment variable")
    client = _get_client()
    spreadsheet = client.open_by_key(spreadsheet_id)
    worksheet = spreadsheet.worksheet(SHEET_NAME)
    return worksheet.get_all_values()


def build_range_message(start_date: date, end_date: date) -> str:
    """Build aggregated report for a date range."""
    all_data = _get_all_sheet_data()

    # Collect data for all days in range
    app_totals: dict[str, dict] = {}
    days_with_data = 0

    current = start_date
    while current <= end_date:
        day_str = _format_day(current)
        day_data = _read_day_data(all_data, day_str)
        if day_data:
            days_with_data += 1
            for app in day_data:
                name = app["app_name"]
                if name not in app_totals:
                    app_totals[name] = {
                        "cost_usd": 0.0, "revenue_usd": 0.0,
                        "profit_usd": 0.0,
                    }
                app_totals[name]["cost_usd"] += app["cost_usd"]
                app_totals[name]["revenue_usd"] += app["revenue_usd"]
                app_totals[name]["profit_usd"] += app["profit_usd"]
        current += timedelta(days=1)

    if not app_totals:
        return (
            f"⚠️ No data for "
            f"{start_date.strftime('%d/%m/%Y')} - {end_date.strftime('%d/%m/%Y')}"
        )

    # Calculate ROAS per app
    for app in app_totals.values():
        cost = app["cost_usd"]
        app["roas"] = (app["revenue_usd"] / cost * 100) if cost > 0 else 0.0

    # Sort by app name
    sorted_apps = sorted(app_totals.items())

    total_cost = sum(a["cost_usd"] for a in app_totals.values())
    total_rev = sum(a["revenue_usd"] for a in app_totals.values())
    total_profit = sum(a["profit_usd"] for a in app_totals.values())
    total_roas = (total_rev / total_cost * 100) if total_cost > 0 else 0.0

    # Build 7-day trends from end_date
    trends = {}
    for name in app_totals:
        trends[name] = _get_7day_trend(all_data, name, end_date)

    # Format
    s = start_date.strftime("%d/%m")
    e = end_date.strftime("%d/%m/%Y")
    lines = [
        f"📊 <b>Report {s} - {e} ({days_with_data}d)</b>",
        "<pre>",
        f"{'#':>2} {'App':<10} {'Cost':>5} {'Rev':>5} {'P/L':>6} {'ROAS':>4} L7D",
    ]

    for idx, (name, d) in enumerate(sorted_apps, 1):
        tr_name = _truncate_name(name, 10)
        trend = trends.get(name, "")
        lines.append(
            f"{idx:>2} {tr_name} {_format_usd(d['cost_usd']):>5} "
            f"{_format_usd(d['revenue_usd']):>5} {_format_usd(d['profit_usd']):>6} "
            f"{_format_roas(d['roas']):>4} {trend}"
        )

    lines.append(f"{'':->42}")
    lines.append(
        f"   {'TOTAL':<10} {_format_usd(total_cost):>5} {_format_usd(total_rev):>5} "
        f"{_format_usd(total_profit):>6} {_format_roas(total_roas):>4}"
    )
    lines.append("</pre>")

    return "\n".join(lines)


def send_telegram_message(
    message: str, chat_id: str | None = None
) -> bool:
    """Send a message to a Telegram chat.

    Args:
        message: HTML formatted message.
        chat_id: Target chat ID. Defaults to TELEGRAM_CHAT_ID env var.

    Returns:
        True if message was sent successfully.
    """
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if chat_id is None:
        chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        logger.warning("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set, skipping")
        return False

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
    }

    resp = requests.post(url, json=payload, timeout=30)

    if resp.status_code == 200:
        logger.info("Telegram message sent successfully")
        return True

    logger.error(
        "Failed to send Telegram message: %s %s", resp.status_code, resp.text
    )
    return False


def send_daily_report(report_date: date) -> bool:
    """Build and send the daily report to Telegram.

    Args:
        report_date: Date to report on.

    Returns:
        True if sent successfully.
    """
    logger.info("Building Telegram report for %s", report_date)
    message = build_telegram_message(report_date)
    return send_telegram_message(message)
