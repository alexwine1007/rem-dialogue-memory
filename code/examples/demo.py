"""Run the local Fast adapter on invented dialogue, with no network access."""
from rem_chat import RemMemory

clock = "2026-12-02T10:00:00+08:00"
with RemMemory(":memory:", "demo") as memory:
    for event_id, time, text in [
        ("u1", "08:30", "外拍先排周六，胶卷带两卷。"),
        ("u2", "09:30", "外拍改在周一，胶卷还是两卷。"),
    ]:
        memory.append(dict(id=event_id, owner_id="demo", session_id="notes",
                           role="user", text=text,
                           occurred_at=f"2026-12-01T{time}:00+08:00"))
    result = memory.recall("外拍时间和胶卷", query_clock=clock)
    memory.validate(result)
    print(result["augmentation_text"])
    memory.withdraw("u1")
    try:
        memory.validate(result)
    except ValueError:
        print("The old result was invalidated after withdrawal.")
    else:
        raise RuntimeError("the old evidence should have been invalidated")
