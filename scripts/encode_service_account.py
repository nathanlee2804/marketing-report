"""Encode service account JSON to base64 for GitHub Secrets.

Usage:
    python scripts/encode_service_account.py path/to/service-account.json
"""

import base64
import sys


def main():
    if len(sys.argv) < 2:
        print("Usage: python encode_service_account.py <path-to-json>")
        sys.exit(1)

    file_path = sys.argv[1]
    with open(file_path, "r") as f:
        content = f.read()

    encoded = base64.b64encode(content.encode()).decode()
    print("\nBase64 encoded (copy this to SHEETS_CREDENTIALS_JSON secret):\n")
    print(encoded)
    print()


if __name__ == "__main__":
    main()
