"""File handoff between a search process and the agent running its commands."""

import json
from uuid import uuid4


def request_advice(root, context, reason):
    request_id = uuid4().hex
    relative_path = f"advice/{request_id}.json"
    request = {
        "request_id": request_id, "reason": reason, "template": context["template"],
        "remaining": context["remaining"], "space": context["space"],
        "current_policy": context["policy"], "best": context["best"],
        "recent_trials": context["trials"][-8:],
        "history_file": str(root / "search.json"),
        "instructions": (
            "结合当前对话中的任务目标、历史成绩和需要时的 trial 目录，选择下一批策略。"
            "将回复保存为单独 JSON 文件，用相同实验目录和 --chat --reply 回复文件续跑，省略 --policy。"
            "policy 可用 sweep_neighbors、sample_neighborhood、sample_global 或 repeat；"
            "只点名 space 中的参数，或用 null 续用当前策略。"
        ),
        "reply_example": {"request_id": request_id, "policy": {
            "operator": "sample_global", "reason": "探索尚未尝试的参数组合"}},
    }
    path = root / relative_path
    path.parent.mkdir(exist_ok=True)
    # Publish the pointer in search.json only after closing this unique file.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(request, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return {"request_id": request_id, "file": relative_path}


def read_policy(reply, pending):
    if not isinstance(reply, dict) or set(reply) != {"request_id", "policy"}:
        raise ValueError("Reply requires exactly request_id and policy")
    if not pending or reply["request_id"] != pending["request_id"]:
        raise ValueError("Reply does not match the pending advice request")
    return reply["policy"]
