#!/usr/bin/env python3
"""Render the records from the offline ae bootstrap checks as version 1 JSON."""
import json
import sys


def render(records):
    result = {
        "schema": 1,
        "workspace": None,
        "workspaces": [],
        "condition": None,
        "procedure": None,
        "checks": [],
        "reads": [],
        "owner_spec": [],
        "notes": [],
        "read_before_acting": None,
        "amendments": None,
        "create_caution": None,
        "next": None,
    }
    for key, value in records:
        if key == "check":
            level, _, message = value.partition(" ")
            if level not in {"ok", "WARN", "FIX", "STOP"} or not message:
                raise ValueError("invalid check record")
            result["checks"].append({"level": level, "message": message.lstrip()})
        elif key == "read_path":
            result["reads"].append({"path": value})
        elif key == "read_detail":
            if not result["reads"] or "detail" in result["reads"][-1]:
                raise ValueError("unexpected read detail")
            result["reads"][-1]["detail"] = value
        elif key == "owner_spec":
            result["owner_spec"].append(value)
        elif key == "workspace_in_repo":
            result["workspaces"].append(value)
        elif key == "note":
            result["notes"].append(value)
        elif key in result and result[key] is None:
            result[key] = value
        else:
            raise ValueError("unexpected or duplicate bootstrap record")
    if not result["condition"] or not result["procedure"]:
        raise ValueError("incomplete bootstrap result")
    result["owner_intent_required"] = (
        result["condition"] in {
            "NO-WORKSPACE", "MISSING", "NOT-INITIALISED", "INVALID", "SPEC-ONLY",
            "LEGACY", "CONFLICT",
        }
        or any(check["level"] == "STOP" for check in result["checks"])
    )
    return result


def main():
    fields = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape").split("\0")
    if fields.pop() != "" or len(fields) % 2:
        raise ValueError("incomplete bootstrap record")
    print(json.dumps(render(zip(fields[::2], fields[1::2]))))


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(f"ae bootstrap --json: {error}")
