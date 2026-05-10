"""
One-off interactive Garmin login.

Run this ONCE from the command line. It will:
  1. Prompt for your Garmin Connect email and password
  2. Handle MFA if your account has it enabled
  3. Exchange credentials for OAuth tokens
  4. Save the tokens to ~/.garminconnect/garmin_tokens.json

The MCP server itself never sees your password — it only reads the cached
token file. Re-run this only if your token expires (rare, ~1yr) or you
change your Garmin password.
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

from garminconnect import Garmin, GarminConnectAuthenticationError


TOKEN_DIR = Path.home() / ".garminconnect"


def main() -> int:
    print("Garmin MCP — one-off login")
    print("=" * 40)
    print(f"Tokens will be saved to: {TOKEN_DIR}")
    print()

    email = input("Garmin email: ").strip()
    password = getpass.getpass("Garmin password: ")

    if not email or not password:
        print("Error: email and password are both required.", file=sys.stderr)
        return 1

    # The library handles MFA via a callback. We pass `input` so it prompts
    # on stdin if a code is needed — works fine in Terminal.
    try:
        client = Garmin(
            email=email,
            password=password,
            prompt_mfa=lambda: input("MFA code: ").strip(),
        )
        # Passing a directory: login both authenticates and persists tokens
        # to that directory. No separate dump step needed.
        client.login(str(TOKEN_DIR))
    except GarminConnectAuthenticationError as e:
        print(f"\nLogin failed: {e}", file=sys.stderr)
        print(
            "Common causes: wrong password, MFA mismatch, or Garmin's "
            "Cloudflare blocking your IP. Try again in a few minutes.",
            file=sys.stderr,
        )
        return 2
    except Exception as e:
        # garminconnect raises a few different exception types; catch broadly
        # so the user gets a useful message rather than a stack trace.
        print(f"\nUnexpected error during login: {e}", file=sys.stderr)
        return 3

    # Tokens were persisted by `login(TOKEN_DIR)` above.
    token_file = TOKEN_DIR / "garmin_tokens.json"

    print()
    print(f"✓ Logged in as: {client.full_name}")
    print(f"✓ Tokens saved to: {token_file}")
    print()
    print("Next: configure Claude Desktop (see README).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
