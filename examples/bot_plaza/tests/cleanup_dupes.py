import sqlite3
from pathlib import Path

db = Path(__file__).resolve().parents[1] / "data" / "plaza.sqlite"
conn = sqlite3.connect(db)
folders = conn.execute("select id, name from folders order by created_at").fetchall()
seen = set()
for folder_id, name in folders:
    if name in seen:
        conn.execute("delete from folder_items where folder_id = ?", (folder_id,))
        conn.execute("delete from folders where id = ?", (folder_id,))
    else:
        seen.add(name)
groups = conn.execute("select id, name from groups order by created_at").fetchall()
seen = set()
for group_id, name in groups:
    if name in seen:
        conn.execute("delete from group_messages where group_id = ?", (group_id,))
        conn.execute("delete from group_members where group_id = ?", (group_id,))
        conn.execute("delete from groups where id = ?", (group_id,))
    else:
        seen.add(name)
conn.commit()
print("folders", conn.execute("select name from folders").fetchall())
print("groups", conn.execute("select name from groups").fetchall())
