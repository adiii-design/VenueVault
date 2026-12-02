"""
Safe Demo Database Reset Script for VenueVault Hackathon Presentations.
Creates a timestamped backup of any existing venuevault.db, then initializes
a clean preloaded SQLite database via db_bridge.init_database().
"""
import os
import shutil
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

DB_PATH = os.environ.get("VENUEVAULT_DB_PATH") or os.path.join(ROOT_DIR, "venuevault.db")


def main():
    if os.path.exists(DB_PATH):
        bak = DB_PATH + ".demo_backup"
        shutil.copy2(DB_PATH, bak)
        os.remove(DB_PATH)
        for suffix in ("-wal", "-shm"):
            if os.path.exists(DB_PATH + suffix):
                os.remove(DB_PATH + suffix)
        print(f"Backed up existing DB to {bak}")

    import db_bridge  # noqa: E402
    db_bridge.init_database()
    print(f"Clean demo database initialized at {DB_PATH}")


if __name__ == "__main__":
    main()
