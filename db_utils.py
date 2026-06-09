#!/usr/bin/env python3
"""SQLite helpers for Typeless history tables."""

import argparse
import sqlite3


def quote_identifier(name):
    """Quote a SQLite identifier."""
    return '"' + name.replace('"', '""') + '"'


def history_user_tables(conn):
    """Return history-like tables that contain a user_id column."""
    rows = conn.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name LIKE 'history%' "
        "ORDER BY name"
    ).fetchall()

    tables = []
    for (name,) in rows:
        columns = [
            row[1]
            for row in conn.execute(f"PRAGMA table_info({quote_identifier(name)})")
        ]
        if "user_id" in columns:
            tables.append((name, "id" in columns))
    return tables


def count_history_rows(db_path):
    """Count unique records across all history tables with user_id columns."""
    with sqlite3.connect(db_path) as conn:
        return _count_records(conn)


def first_history_user_id(db_path):
    """Return the first non-empty user_id found in any history table."""
    with sqlite3.connect(db_path) as conn:
        for table, _ in history_user_tables(conn):
            row = conn.execute(
                f"SELECT user_id FROM {quote_identifier(table)} "
                "WHERE user_id IS NOT NULL AND user_id != '' LIMIT 1"
            ).fetchone()
            if row:
                return row[0]
    return ""


def update_history_user_ids(db_path, old_user_id, new_user_id):
    """Replace user_id in all history tables and return updated records."""
    with sqlite3.connect(db_path) as conn:
        updated_records = _count_records(conn, old_user_id)
        updated_rows = 0
        for table, _ in history_user_tables(conn):
            cur = conn.execute(
                f"UPDATE {quote_identifier(table)} "
                "SET user_id = ? WHERE user_id = ?",
                (new_user_id, old_user_id),
            )
            updated_rows += cur.rowcount if cur.rowcount != -1 else 0
        conn.commit()
        return updated_records or updated_rows


def count_history_rows_for_user(db_path, user_id):
    """Count unique records belonging to one user across all history tables."""
    with sqlite3.connect(db_path) as conn:
        return _count_records(conn, user_id)


def _count_records(conn, user_id=None):
    """Count unique history ids, falling back to table row counts."""
    unique_ids = set()
    fallback_rows = 0

    for table, has_id in history_user_tables(conn):
        quoted = quote_identifier(table)
        where = ""
        params = ()
        if user_id is not None:
            where = " WHERE user_id = ?"
            params = (user_id,)

        if has_id:
            for (record_id,) in conn.execute(
                f"SELECT id FROM {quoted}{where}", params
            ):
                unique_ids.add(record_id)
        else:
            (count,) = conn.execute(
                f"SELECT COUNT(*) FROM {quoted}{where}", params
            ).fetchone()
            fallback_rows += count

    return len(unique_ids) + fallback_rows


def main():
    parser = argparse.ArgumentParser(description="Typeless database helpers")
    sub = parser.add_subparsers(dest="command", required=True)

    p_count = sub.add_parser("count")
    p_count.add_argument("db_path")

    p_first_user = sub.add_parser("first-user-id")
    p_first_user.add_argument("db_path")

    p_update = sub.add_parser("update-user-id")
    p_update.add_argument("db_path")
    p_update.add_argument("old_user_id")
    p_update.add_argument("new_user_id")

    p_count_user = sub.add_parser("count-user-id")
    p_count_user.add_argument("db_path")
    p_count_user.add_argument("user_id")

    args = parser.parse_args()

    if args.command == "count":
        print(count_history_rows(args.db_path))
    elif args.command == "first-user-id":
        print(first_history_user_id(args.db_path))
    elif args.command == "update-user-id":
        print(
            update_history_user_ids(
                args.db_path, args.old_user_id, args.new_user_id
            )
        )
    elif args.command == "count-user-id":
        print(count_history_rows_for_user(args.db_path, args.user_id))


if __name__ == "__main__":
    main()
