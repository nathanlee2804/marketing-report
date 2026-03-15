"""Google Sheets writer - Write daily report to 'Database - ReportMarketing' sheet.

Only writes 4 columns:
  B (DAY)            - date value
  D (APP LABEL)      - app name text
  E (ADS SPEND VND)  - raw number (no formatting)
  G (REVENUE USD)    - raw number (no formatting)

All other columns have formulas:
  A (MONTH)          - derived from B
  C (CURRENCCY RATE) - ARRAYFORMULA using GOOGLEFINANCE
  F (ADS SPEND USD)  - formula =E/C
  H (PROFIT USD)     - ARRAYFORMULA =G-F
  I (ROAS %)         - formula
  J (REVENUE VND)    - formula =C*G
"""

import base64
import json
import logging
import os
from datetime import date, timedelta

import gspread
from google.oauth2.credentials import Credentials

from .report_builder import DailyReport

logger = logging.getLogger(__name__)

SHEET_NAME = "Database - ReportMarketing"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_client() -> gspread.Client:
    """Build gspread client from OAuth2 credentials in environment variable."""
    encoded = os.environ.get("SHEETS_CREDENTIALS_JSON")
    if not encoded:
        raise ValueError("Missing SHEETS_CREDENTIALS_JSON environment variable")

    creds_json = json.loads(base64.b64decode(encoded))
    credentials = Credentials(
        token=creds_json.get("token"),
        refresh_token=creds_json["refresh_token"],
        token_uri=creds_json.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=creds_json["client_id"],
        client_secret=creds_json["client_secret"],
        scopes=SCOPES,
    )
    return gspread.authorize(credentials)


def _format_day(report_date: date) -> str:
    """Format date like '3/15/2026' (M/D/YYYY, no leading zeros)."""
    return f"{report_date.month}/{report_date.day}/{report_date.year}"


def _find_last_data_row(all_data: list[list[str]]) -> int:
    """Find the last row that has data (DAY column B is non-empty).

    Returns:
        1-indexed row number of the last data row.
    """
    last = 1
    for i, row in enumerate(all_data):
        if len(row) > 1 and row[1]:  # Column B (DAY)
            last = i + 1
    return last


def _find_rows_for_date(
    all_data: list[list[str]], day_str: str
) -> dict[str, int]:
    """Find existing row numbers for a given date, keyed by app label.

    Returns:
        Dict of app_label -> row_number (1-indexed).
    """
    result: dict[str, int] = {}
    for i, row in enumerate(all_data[1:], start=2):
        if len(row) >= 4 and row[1] == day_str:
            result[row[3]] = i
    return result


def verify_previous_day(
    report: DailyReport,
    report_date: date,
) -> dict[str, dict]:
    """Verify data for the previous day exists in the sheet."""
    spreadsheet_id = os.environ.get("SPREADSHEET_ID")
    if not spreadsheet_id:
        return {}

    prev_date = report_date - timedelta(days=1)
    prev_day_str = _format_day(prev_date)

    client = _get_client()
    spreadsheet = client.open_by_key(spreadsheet_id)
    worksheet = spreadsheet.worksheet(SHEET_NAME)
    all_data = worksheet.get_all_values()

    prev_rows = _find_rows_for_date(all_data, prev_day_str)

    if not prev_rows:
        logger.warning(
            "No data found for previous day %s - may need backfill",
            prev_day_str,
        )
        return {"_missing": {"date": prev_day_str, "status": "missing"}}

    logger.info(
        "Previous day %s: found %d app rows in sheet",
        prev_day_str,
        len(prev_rows),
    )
    return {"_ok": {"date": prev_day_str, "count": len(prev_rows), "status": "ok"}}


def _get_app_order(all_data: list[list[str]]) -> list[str]:
    """Get the app label order from the most recent day in the sheet.

    This ensures new rows follow the same dropdown order as existing data.
    """
    # Find last date
    last_date = ""
    for row in all_data[1:]:
        if len(row) >= 4 and row[1] and row[0]:
            last_date = row[1]

    if not last_date:
        return []

    # Get app names in order for that date
    apps = []
    for row in all_data[1:]:
        if len(row) >= 4 and row[1] == last_date:
            apps.append(row[3])
    return apps


def _copy_data_validation(
    spreadsheet: gspread.Spreadsheet,
    worksheet: gspread.Worksheet,
    insert_start: int,
    num_rows: int,
) -> None:
    """Copy data validation (dropdown) for column D from existing rows to new rows.

    Uses Sheets API batchUpdate with copyPaste to copy validation from
    the row above insert_start to all new rows.
    """
    sheet_id = worksheet.id
    source_row = insert_start - 1  # Copy from last existing data row

    # CopyPaste request: copy ONLY data validation from source row D to new rows D
    requests = [
        {
            "copyPaste": {
                "source": {
                    "sheetId": sheet_id,
                    "startRowIndex": source_row - 1,  # 0-indexed
                    "endRowIndex": source_row,
                    "startColumnIndex": 3,  # Column D (0-indexed)
                    "endColumnIndex": 4,
                },
                "destination": {
                    "sheetId": sheet_id,
                    "startRowIndex": insert_start - 1,  # 0-indexed
                    "endRowIndex": insert_start - 1 + num_rows,
                    "startColumnIndex": 3,
                    "endColumnIndex": 4,
                },
                "pasteType": "PASTE_DATA_VALIDATION",
            }
        }
    ]

    spreadsheet.batch_update({"requests": requests})
    logger.info(
        "Copied data validation for column D to rows %d-%d",
        insert_start,
        insert_start + num_rows - 1,
    )


def write_report(report: DailyReport, admob_names: list[str]) -> str:
    """Write daily report to 'Database - ReportMarketing' sheet.

    Only writes columns B (DAY), D (APP LABEL), E (ADS SPEND VND), G (REVENUE USD).
    All other columns have formulas that auto-calculate.

    Args:
        report: DailyReport to write.
        admob_names: Ordered list of AdMob account names (unused, kept for compat).

    Returns:
        URL of the updated spreadsheet.
    """
    spreadsheet_id = os.environ.get("SPREADSHEET_ID")
    if not spreadsheet_id:
        raise ValueError("Missing SPREADSHEET_ID environment variable")

    report_date = date.fromisoformat(report.date)
    day_str = _format_day(report_date)

    client = _get_client()
    spreadsheet = client.open_by_key(spreadsheet_id)
    worksheet = spreadsheet.worksheet(SHEET_NAME)

    all_data = worksheet.get_all_values()
    existing_rows = _find_rows_for_date(all_data, day_str)

    # Build lookup: app_name -> app_report
    report_lookup = {app.app_name: app for app in report.app_reports}

    # Separate updates vs new inserts
    update_ranges: list[dict] = []
    new_rows: list[tuple[str, float, float]] = []  # (app_name, cost_vnd, revenue_usd)

    for app_report in report.app_reports:
        app_name = app_report.app_name
        cost_vnd = round(app_report.cost_vnd)
        revenue_usd = round(app_report.total_revenue_usd, 2)

        if app_name in existing_rows:
            row_num = existing_rows[app_name]
            # Update only E (cost VND) and G (revenue USD)
            update_ranges.append({
                "range": f"E{row_num}",
                "values": [[cost_vnd]],
            })
            update_ranges.append({
                "range": f"G{row_num}",
                "values": [[revenue_usd]],
            })
        else:
            new_rows.append((app_name, cost_vnd, revenue_usd))

    # Batch update existing rows
    if update_ranges:
        worksheet.batch_update(
            update_ranges, value_input_option="USER_ENTERED"
        )
        logger.info(
            "Updated %d existing rows for %s",
            len(update_ranges) // 2,
            day_str,
        )

    # Insert new rows right after last data row
    if new_rows:
        last_data_row = _find_last_data_row(all_data)
        insert_start = last_data_row + 1

        # Get app order from previous day to maintain dropdown order
        app_order = _get_app_order(all_data)

        # Sort new_rows by previous day order, fallback to alphabetical
        if app_order:
            order_map = {name: i for i, name in enumerate(app_order)}
            new_rows.sort(key=lambda x: order_map.get(x[0], 999))

        insert_ranges: list[dict] = []
        formula_ranges: list[dict] = []
        for offset, (app_name, cost_vnd, revenue_usd) in enumerate(new_rows):
            row_num = insert_start + offset

            # B: date
            insert_ranges.append({
                "range": f"B{row_num}",
                "values": [[day_str]],
            })
            # D: app label
            insert_ranges.append({
                "range": f"D{row_num}",
                "values": [[app_name]],
            })
            # E: ads spend VND (raw number)
            insert_ranges.append({
                "range": f"E{row_num}",
                "values": [[cost_vnd]],
            })
            # G: revenue USD (raw number)
            insert_ranges.append({
                "range": f"G{row_num}",
                "values": [[revenue_usd]],
            })

            # Per-row formulas: A, F, J
            formula_ranges.append({
                "range": f"A{row_num}",
                "values": [[f"=year(B{row_num})*100+month(B{row_num})"]],
            })
            formula_ranges.append({
                "range": f"F{row_num}",
                "values": [[f"=E{row_num}/C{row_num}"]],
            })
            formula_ranges.append({
                "range": f"J{row_num}",
                "values": [[f"=C{row_num}*G{row_num}"]],
            })

        worksheet.batch_update(
            insert_ranges, value_input_option="USER_ENTERED"
        )
        worksheet.batch_update(
            formula_ranges, value_input_option="USER_ENTERED"
        )

        # Copy data validation (dropdown) for column D from existing rows
        _copy_data_validation(spreadsheet, worksheet, insert_start, len(new_rows))

        logger.info(
            "Inserted %d new rows for %s at row %d",
            len(new_rows),
            day_str,
            insert_start,
        )

    url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}"
    logger.info("Report written to: %s", url)
    return url
