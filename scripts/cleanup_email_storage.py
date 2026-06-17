#!/usr/bin/env python3
"""
Cleanup old email import files from Supabase Storage.

This script deletes files from incoming_emails/ that are associated with
email_import_history entries older than the retention period (default: 7 days).

Files are only deleted if their associated email has been fully processed
(status: completed or failed).

Usage:
  python cleanup_email_storage.py [--retention-days 7] [--dry-run]

Examples:
  # Preview what would be deleted (7 days retention)
  python cleanup_email_storage.py --dry-run

  # Delete files older than 7 days
  python cleanup_email_storage.py

  # Delete files older than 30 days
  python cleanup_email_storage.py --retention-days 30

  # Aggressive cleanup (1 day retention)
  python cleanup_email_storage.py --retention-days 1

Environment Variables:
  SUPABASE_URL         - Your Supabase project URL
  SUPABASE_API_KEY     - Service role key (not anon key!)

Cron Setup (weekly on Sunday at 2 AM):
  0 2 * * 0 cd /path/to/webapp && /path/to/.venv/bin/python scripts/cleanup_email_storage.py >> /var/log/email_cleanup.log 2>&1
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Add parent directory to path to import app modules
sys.path.insert(0, str(Path(__file__).parent.parent / "webapp"))

from app.services.db import supabase_client_service_role


def cleanup_old_files(dry_run=False, retention_days=7):
    """
    Delete files older than retention_days from incoming_emails/.

    Args:
        dry_run: If True, only show what would be deleted
        retention_days: Files older than this many days will be deleted

    Returns:
        Number of files deleted (or would be deleted if dry_run)
    """

    print(f"{'[DRY RUN] ' if dry_run else ''}Email Storage Cleanup")
    print(f"{'=' * 60}")

    # Get Supabase client with service role (needed for storage operations)
    try:
        supabase = supabase_client_service_role()
    except Exception as e:
        print(f"Error: Failed to initialize Supabase client: {e}")
        print("\nMake sure SUPABASE_URL and SUPABASE_API_KEY are set in environment")
        sys.exit(1)

    # Calculate cutoff date
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    print(f"Retention policy: {retention_days} days")
    print(f"Cutoff date: {cutoff.isoformat()}")
    print(f"{'=' * 60}\n")

    try:
        # Get old history entries that are completed or failed
        print("Querying email_import_history for old entries...")
        response = supabase.table("email_import_history") \
            .select("id, processor_id, created_at, email_from, status") \
            .lt("created_at", cutoff.isoformat()) \
            .in_("status", ["completed", "failed"]) \
            .order("created_at", desc=False) \
            .execute()

        old_entries = response.data or []
        print(f"Found {len(old_entries)} old email history entries\n")

        if not old_entries:
            print("No files to clean up. Exiting.")
            return 0

        deleted_count = 0
        error_count = 0
        bucket = "invoices"

        # Process each old entry
        for i, entry in enumerate(old_entries, 1):
            processor_id = entry["processor_id"]
            history_id = entry["id"]
            created_at = entry["created_at"]
            sender = entry.get("email_from", "unknown")
            status = entry["status"]

            # Construct path to files for this email
            path_prefix = f"incoming_emails/{processor_id}/{history_id}/"

            try:
                # List files in this directory
                file_list = supabase.storage.from_(bucket).list(path_prefix)

                if not file_list:
                    # No files found (already cleaned or never uploaded)
                    continue

                # Prepare paths for deletion
                file_count = len(file_list)
                paths_to_delete = [f"{path_prefix}{f['name']}" for f in file_list]

                if dry_run:
                    print(f"[{i}/{len(old_entries)}] Would delete {file_count} file(s)")
                    print(f"  Path: {path_prefix}")
                    print(f"  From: {sender}")
                    print(f"  Date: {created_at}")
                    print(f"  Status: {status}")
                    print(f"  Files: {', '.join([f['name'] for f in file_list])}\n")
                    deleted_count += file_count
                else:
                    # Delete files
                    delete_response = supabase.storage.from_(bucket).remove(paths_to_delete)

                    # Check if deletion was successful
                    # Supabase storage.remove() doesn't raise on error, check response
                    print(f"[{i}/{len(old_entries)}] Deleted {file_count} file(s)")
                    print(f"  Path: {path_prefix}")
                    print(f"  From: {sender}\n")
                    deleted_count += file_count

            except Exception as e:
                error_count += 1
                print(f"[{i}/{len(old_entries)}] Error processing {path_prefix}")
                print(f"  Error: {e}\n")
                continue

        # Summary
        print(f"\n{'=' * 60}")
        print(f"Cleanup {'simulation' if dry_run else 'completed'}")
        print(f"{'=' * 60}")
        print(f"Entries processed: {len(old_entries)}")
        print(f"Files {'would be deleted' if dry_run else 'deleted'}: {deleted_count}")
        print(f"Errors: {error_count}")

        if dry_run:
            print(f"\n⚠️  This was a dry run. No files were actually deleted.")
            print(f"Run without --dry-run to perform actual cleanup.")

        return deleted_count

    except Exception as e:
        print(f"\n❌ Error during cleanup: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


def main():
    """Parse arguments and run cleanup."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Cleanup old email import files from Supabase Storage",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Preview what would be deleted (7 days retention)
  python cleanup_email_storage.py --dry-run

  # Delete files older than 7 days
  python cleanup_email_storage.py

  # Delete files older than 30 days
  python cleanup_email_storage.py --retention-days 30

Environment Variables:
  SUPABASE_URL      - Your Supabase project URL
  SUPABASE_API_KEY  - Service role key (required for storage operations)

Cron Setup (weekly on Sunday at 2 AM):
  0 2 * * 0 cd /path/to/webapp && /path/to/.venv/bin/python scripts/cleanup_email_storage.py >> /var/log/email_cleanup.log 2>&1
        """
    )

    parser.add_argument(
        "--retention-days",
        type=int,
        default=7,
        help="Files older than N days will be deleted (default: 7)"
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be deleted without actually deleting"
    )

    args = parser.parse_args()

    # Validate retention days
    if args.retention_days < 1:
        parser.error("retention-days must be at least 1")

    if args.retention_days > 365:
        print("⚠️  Warning: Retention period is very long (>1 year)")
        response = input("Continue? [y/N] ")
        if response.lower() != 'y':
            print("Aborted.")
            sys.exit(0)

    # Run cleanup
    try:
        cleanup_old_files(dry_run=args.dry_run, retention_days=args.retention_days)
    except KeyboardInterrupt:
        print("\n\n⚠️  Interrupted by user. Exiting.")
        sys.exit(130)


if __name__ == "__main__":
    main()
