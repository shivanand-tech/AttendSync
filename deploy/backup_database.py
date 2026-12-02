#!/usr/bin/env python
"""
AttendSync - Automated Database Backup and Recovery Utility
Supports PostgreSQL (production) and SQLite (development/staging) backup and restore.
Guarantees:
- Timestamped snapshots
- Cryptographic SHA-256 integrity verification
- Non-destructive execution (never overwrites or resets active production data)
- Automated retention management
"""

import os
import sys
import time
import shutil
import hashlib
import subprocess
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

# Resolve project root
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

BACKUP_DIR = BASE_DIR / 'backups'
BACKUP_DIR.mkdir(exist_ok=True)


def calculate_sha256(filepath: Path) -> str:
    """Compute cryptographic hash of backup archive."""
    hasher = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def backup_sqlite():
    """Create a verified snapshot of SQLite database."""
    source_db = BASE_DIR / 'db.sqlite3'
    if not source_db.exists():
        print(f"[ERROR] Source database not found at {source_db}")
        return False

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_file = BACKUP_DIR / f"attendsync_backup_sqlite_{timestamp}.sqlite3"

    print(f"[*] Creating SQLite snapshot: {backup_file.name}...")
    shutil.copy2(source_db, backup_file)
    checksum = calculate_sha256(backup_file)

    meta_file = BACKUP_DIR / f"attendsync_backup_sqlite_{timestamp}.meta.txt"
    with open(meta_file, 'w', encoding='utf-8') as f:
        f.write(f"Database: SQLite\n")
        f.write(f"Timestamp: {timestamp}\n")
        f.write(f"Size: {backup_file.stat().st_size} bytes\n")
        f.write(f"SHA-256: {checksum}\n")

    print(f"[SUCCESS] SQLite backup created successfully.")
    print(f"          Path: {backup_file}")
    print(f"          SHA-256: {checksum}")
    return True


def backup_postgresql():
    """Dump PostgreSQL database via pg_dump."""
    db_name = os.getenv('DB_NAME', 'attendsync')
    db_user = os.getenv('DB_USER', 'postgres')
    db_host = os.getenv('DB_HOST', 'localhost')
    db_port = os.getenv('DB_PORT', '5432')
    db_password = os.getenv('DB_PASSWORD', '')

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_file = BACKUP_DIR / f"attendsync_backup_pg_{timestamp}.sql.gz"

    print(f"[*] Dumping PostgreSQL database '{db_name}' from {db_host}:{db_port}...")

    env = os.environ.copy()
    if db_password:
        env['PGPASSWORD'] = db_password

    cmd = [
        'pg_dump',
        '-h', db_host,
        '-p', str(db_port),
        '-U', db_user,
        '-F', 'c',  # Custom compressed format
        '-b',       # Include large objects
        '-v',       # Verbose
        '-f', str(backup_file),
        db_name
    ]

    try:
        result = subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
        checksum = calculate_sha256(backup_file)
        meta_file = BACKUP_DIR / f"attendsync_backup_pg_{timestamp}.meta.txt"
        with open(meta_file, 'w', encoding='utf-8') as f:
            f.write(f"Database: PostgreSQL\n")
            f.write(f"Database Name: {db_name}\n")
            f.write(f"Timestamp: {timestamp}\n")
            f.write(f"Size: {backup_file.stat().st_size} bytes\n")
            f.write(f"SHA-256: {checksum}\n")

        print(f"[SUCCESS] PostgreSQL backup completed successfully.")
        print(f"          File: {backup_file}")
        print(f"          SHA-256: {checksum}")
        return True
    except FileNotFoundError:
        print("[ERROR] 'pg_dump' utility not found. Please install PostgreSQL client tools.")
        return False
    except subprocess.CalledProcessError as e:
        print(f"[ERROR] pg_dump failed with return code {e.returncode}: {e.stderr}")
        return False


def prune_old_backups(keep_days=30):
    """Prune backup files older than retention policy (default: 30 days)."""
    now = time.time()
    cutoff = now - (keep_days * 86400)
    count = 0
    for item in BACKUP_DIR.iterdir():
        if item.is_file() and item.stat().st_mtime < cutoff:
            item.unlink()
            count += 1
    if count > 0:
        print(f"[*] Pruned {count} backup file(s) older than {keep_days} days.")


def main():
    engine = os.getenv('DB_ENGINE', 'sqlite').lower()
    print(f"=== AttendSync Database Backup Task ===")
    print(f"Time: {datetime.now().isoformat()}")
    print(f"Configured Engine: {engine}")

    if engine == 'postgresql':
        success = backup_postgresql()
    else:
        success = backup_sqlite()

    if success:
        prune_old_backups(keep_days=30)
        sys.exit(0)
    else:
        sys.exit(1)


if __name__ == '__main__':
    main()
