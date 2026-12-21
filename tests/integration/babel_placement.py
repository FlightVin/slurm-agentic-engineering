"""Fail-closed scheduler evidence for Babel qualification fixtures."""
import re


def fixture_tres(tres, gpus, *, cpus=1, memory="1G"):
    fields = {}
    typed = []
    for entry in tres.split(","):
        key, sep, value = entry.partition("=")
        if not sep or key in fields:
            return False
        if key in ("cpu", "mem", "node", "billing", "gres/gpu"):
            fields[key] = value
        elif gpus and key.startswith("gres/gpu:") and value.isdecimal():
            fields[key] = value
            typed.append(int(value))
        else:
            return False
    return (fields.get("cpu") == str(cpus) and fields.get("mem") == memory and fields.get("node") == "1"
            and (fields.get("gres/gpu") == str(gpus) if gpus else "gres/gpu" not in fields)
            and (not typed or sum(typed) == gpus))


def placement(call, values, forbidden, policy, partition, qos, gpus):
    user, account, node = (policy[k] for k in ("user", "account", "node"))
    if call("id", "-un") != user:
        raise ValueError("wrong Unix identity")
    config = call("scontrol", "show", "config")
    clusters = re.findall(r"(?m)^ClusterName\s*=\s*(\S+)\s*$", config)
    if clusters != ["babel"]:
        raise ValueError("wrong scheduler cluster")
    rows = call("sacctmgr", "-nP", "show", "assoc", "where", f"user={user}",
                f"account={account}", "format=Cluster,User,Account,Partition,QOS")
    scopes = [row.rstrip("|").split("|") for row in rows.splitlines()]
    matches = [fields for fields in scopes if fields[:3] == ["babel", user, account]
               and len(fields) == 5 and fields[3] in ("", partition)]
    if len(matches) != 1 or qos not in matches[0][4].split(","):
        raise ValueError("association or QoS is denied or ambiguous")

    inventory = call("scontrol", "-a", "-o", "show", "partition").splitlines()
    parts = {}
    for line in inventory:
        part = values(line)
        name = part.get("PartitionName")
        if not name or name in parts:
            raise ValueError("ambiguous partition inventory")
        parts[name] = part
    node_lines = call("scontrol", "-o", "show", "node", node).splitlines()
    if len(node_lines) != 1 or forbidden(node_lines[0]):
        raise ValueError("excluded or ambiguous node")
    info = values(node_lines[0])
    memberships = set(info.get("Partitions", "").split(","))
    observed = call("sinfo", "-a", "-N", "-h", "-n", node, "-o", "%N|%P")
    pairs = [row.split("|") for row in observed.splitlines()]
    if (not pairs or any(len(pair) != 2 or pair[0] != node for pair in pairs)
            or {pair[1].rstrip("*") for pair in pairs} != memberships
            or not memberships <= {"general", "preempt"} or not memberships <= parts.keys()
            or partition not in memberships):
        raise ValueError("mixed or unverified node memberships")
    for name, part in parts.items():
        if any(forbidden(part.get(k, "")) for k in ("PartitionName", "QoS", "AllowQos")):
            hosts = part.get("Nodes")
            if not hosts:
                raise ValueError("excluded partition membership missing")
            if node in call("scontrol", "show", "hostnames", hosts).splitlines():
                raise ValueError("node in excluded partition list")
    chosen = parts[partition]
    groups = chosen.get("AllowGroups", "").split(",")
    if (chosen.get("State") != "UP" or qos not in chosen.get("AllowQos", "").split(",")
            or qos in chosen.get("DenyQos", "").split(",") or chosen.get("ReqResv") != "NO"
            or not ({"ALL", account} & set(chosen.get("AllowAccounts", "").split(",")))
            or account in chosen.get("DenyAccounts", "").split(",")
            or not ("ALL" in groups or set(groups) & set(call("id", "-Gn").split()))):
        raise ValueError("partition, group, account or QoS is denied")
    if (info.get("NodeName") != node or not re.match(r"^(IDLE|MIXED|ALLOCATED)(?:\+|$)", info.get("State", ""))
            or re.search(r"DRAIN|FAIL|MAINT|RESERVED|NO_RESPOND|POWER|REBOOT", info.get("State", ""))
            or (gpus and not info.get("Gres", "").startswith("gpu:"))):
        raise ValueError("node unavailable for requested resources")
    reservations = call("scontrol", "-a", "-o", "show", "reservation")
    if reservations and reservations != "No reservations in the system":
        for row in reservations.splitlines():
            res = values(row)
            hosts = res.get("Nodes")
            if not res.get("ReservationName") or not hosts or hosts == "(null)":
                raise ValueError("unresolved reservation placement")
            if node in call("scontrol", "show", "hostnames", hosts).splitlines():
                raise ValueError("node belongs to an active or scheduled reservation")
