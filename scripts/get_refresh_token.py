"""Helper script to generate OAuth2 refresh tokens.

Run this locally to get refresh tokens for Google Ads and AdMob accounts.
You need the client_secret.json downloaded from Google Cloud Console.

Usage:
    python scripts/get_refresh_token.py --type ads
    python scripts/get_refresh_token.py --type admob
    python scripts/get_refresh_token.py --type sheets
"""

import argparse
import json
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = {
    "ads": ["https://www.googleapis.com/auth/adwords"],
    "admob": ["https://www.googleapis.com/auth/admob.report"],
    "sheets": [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ],
}


def get_refresh_token(client_secret_path: str, token_type: str) -> None:
    scopes = SCOPES.get(token_type)
    if not scopes:
        print(f"Invalid type: {token_type}. Use 'ads' or 'admob'.")
        sys.exit(1)

    print(f"\n--- Getting refresh token for: {token_type.upper()} ---")
    print(f"Scopes: {scopes}")
    print(f"Client secret: {client_secret_path}\n")

    flow = InstalledAppFlow.from_client_secrets_file(
        client_secret_path, scopes=scopes
    )
    credentials = flow.run_local_server(port=8080)

    print("\n" + "=" * 60)
    print("SUCCESS! Save these values:")
    print("=" * 60)
    print(f"  Refresh Token : {credentials.refresh_token}")
    print(f"  Client ID     : {credentials.client_id}")
    print(f"  Client Secret : {credentials.client_secret}")
    print("=" * 60)

    # For AdMob/Sheets: output base64-encoded JSON for env var
    if token_type in ("admob", "sheets"):
        import base64

        creds_dict = {
            "refresh_token": credentials.refresh_token,
            "client_id": credentials.client_id,
            "client_secret": credentials.client_secret,
            "token_uri": "https://oauth2.googleapis.com/token",
        }
        encoded = base64.b64encode(
            json.dumps(creds_dict).encode()
        ).decode()
        env_name = "SHEETS_CREDENTIALS_JSON" if token_type == "sheets" else "ADMOB_CREDENTIALS_X"
        print(f"\n  Base64 (for {env_name} env var):")
        print(f"  {encoded}")
        print()


def main():
    parser = argparse.ArgumentParser(
        description="Get OAuth2 refresh tokens for Google Ads / AdMob"
    )
    parser.add_argument(
        "--type",
        required=True,
        choices=["ads", "admob", "sheets"],
        help="Token type: 'ads' for Google Ads, 'admob' for AdMob, 'sheets' for Google Sheets",
    )
    parser.add_argument(
        "--client-secret",
        default="client_secret.json",
        help="Path to client_secret.json (default: client_secret.json)",
    )
    args = parser.parse_args()
    get_refresh_token(args.client_secret, args.type)


if __name__ == "__main__":
    main()
