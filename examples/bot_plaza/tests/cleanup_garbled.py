import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parents[1] / "data" / "plaza.sqlite"
conn = sqlite3.connect(db)
print(conn.execute("select id, name from folders").fetchall())
conn.execute("delete from folder_items where folder_id in (select id from folders where instr(name, char(63)) > 0)")
conn.execute("delete from folders where instr(name, char(63)) > 0")
conn.commit()
print(conn.execute("select id, name from folders").fetchall())
