#!/usr/bin/env python3
"""Start Grok inside its private network namespace.

Usage: grok_forward.py PORT SOCKET HOST_NETNS HOST_PIDNS MODE -- COMMAND...

This program checks the namespace, listens on loopback, and forwards each
connection to the relay's Unix socket. It is not a security boundary: the
shell of an edit turn shares this namespace. The namespace and the relay are.
"""
import os
import resource
import socket
import sys
import threading

CONNECTION_LIMIT = 32
FILE_LIMIT = 512 * 1024 * 1024
TASK_LIMIT = 4096
REFUSED = 97


def refuse(code):
    os.write(2, f"ae-grok: namespace check failed ({code})\n".encode())
    os._exit(REFUSED)


def reachable(family, address):
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.settimeout(1)
            probe.connect(address)
        return True
    except OSError:
        return False


def check(path, host_net, host_pid, mode):
    """Fail closed when the namespace is not the one the supervisor asked for."""
    if os.readlink("/proc/self/ns/net") == host_net:
        refuse("network namespace")
    if os.readlink("/proc/self/ns/pid") == host_pid:
        refuse("process namespace")
    if [name for _index, name in socket.if_nameindex()] != ["lo"]:
        refuse("network interfaces")
    with open("/proc/net/route", encoding="ascii") as routes:
        if any(line.split()[0] != "lo" for line in routes.read().splitlines()[1:] if line.strip()):
            refuse("network routes")
    # The relay listens on this port on the host. Here nothing may answer yet.
    if reachable(socket.AF_INET, ("127.0.0.1", PORT)) or reachable(socket.AF_INET, ("192.0.2.1", 443)):
        refuse("host network")
    if not reachable(socket.AF_UNIX, path):
        refuse("relay socket")
    with open("/proc/self/status", encoding="ascii") as status:
        fields = dict(line.split(":", 1) for line in status.read().splitlines() if ":" in line)
    if fields.get("NoNewPrivs", "").strip() != "1" or int(fields.get("CapEff", "1"), 16):
        refuse("privileges")
    if fields.get("Seccomp", "").strip() != "2":
        refuse("system call filter")
    writable = not os.statvfs("/workspace").f_flag & os.ST_RDONLY
    if writable != (mode == "edit"):
        refuse("worktree access")


def pump(source, target):
    try:
        while True:
            data = source.recv(65_536)
            if not data:
                break
            target.sendall(data)
    except OSError:
        pass
    finally:
        for end, how in ((target, socket.SHUT_WR), (source, socket.SHUT_RD)):
            try:
                end.shutdown(how)
            except OSError:
                pass


def serve(client, path, slots):
    try:
        with client, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as upstream:
            upstream.connect(path)
            back = threading.Thread(target=pump, args=(upstream, client), daemon=True)
            back.start()
            pump(client, upstream)
            back.join()
    except OSError:
        pass
    finally:
        slots.release()


def forward(listener, path):
    slots = threading.BoundedSemaphore(CONNECTION_LIMIT)
    while True:
        try:
            client, _peer = listener.accept()
        except OSError:
            continue
        if not slots.acquire(blocking=False):
            client.close()
            continue
        try:
            threading.Thread(target=serve, args=(client, path, slots), daemon=True).start()
        except RuntimeError:
            client.close()
            slots.release()


def cap(kind, limit):
    _soft, hard = resource.getrlimit(kind)
    limit = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
    resource.setrlimit(kind, (limit, limit))


def main(argv):
    global PORT
    port, path, host_net, host_pid, mode, separator, *command = argv
    if separator != "--" or not command:
        refuse("arguments")
    PORT = int(port)
    try:
        check(path, host_net, host_pid, mode)
    except (OSError, ValueError, IndexError):
        refuse("unreadable state")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    cap(resource.RLIMIT_FSIZE, FILE_LIMIT)
    # Since Linux 5.14 this limit counts only the tasks of this user namespace.
    release = os.uname().release.split(".")
    if (int(release[0]), int("".join(c for c in release[1] if c.isdigit()) or 0)) >= (5, 14):
        cap(resource.RLIMIT_NPROC, TASK_LIMIT)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", PORT))
    listener.listen(CONNECTION_LIMIT)
    if os.fork() == 0:
        # Hold no pipe of the supervisor, so that the turn ends with Grok.
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        os.close(null)
        try:
            forward(listener, path)
        finally:
            os._exit(0)
    listener.close()
    os.execv(command[0], command)


PORT = 0

if __name__ == "__main__":
    main(sys.argv[1:])
