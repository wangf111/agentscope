import sqlite3
from pathlib import Path

conn = sqlite3.connect(Path(__file__).resolve().parents[1] / "data" / "plaza.sqlite")
rows = conn.execute("select id from groups where name = ?", ("接口测试群",)).fetchall()
for (group_id,) in rows:
    conn.execute("delete from group_messages where group_id = ?", (group_id,))
    conn.execute("delete from group_members where group_id = ?", (group_id,))
    conn.execute("delete from inbox where kind = 'group' and ref_id = ?", (group_id,))
    conn.execute("delete from groups where id = ?", (group_id,))
conn.commit()
print(conn.execute("select name from groups").fetchall())
