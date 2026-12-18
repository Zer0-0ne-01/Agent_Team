"""Inspect the Git index without printing matched values."""

import os
import re
import subprocess

pattern = re.compile(
    rb"sk-[a-zA-Z0-9_-]{24,}|gh[pousr]_[a-zA-Z0-9]{30,}|github_pat_[\w]{40,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|AKIA[A-Z0-9]{16}"
)
keys = [
    os.environ[k].encode()
    for k in (
        "OPENAI_API_KEY", "OPENROUTER_API_KEY", "AGENT_TEAM_LLM_API_KEY",
        "GIGACHAT_API_KEY", "CLOUD_RU_FOUNDATION_MODELS_API_KEY",
    )
    if os.environ.get(k)
]
bad = False
index = subprocess.check_output(["git", "ls-files", "-s", "-z"])
objects = {item.split()[1] for item in index.split(b"\0") if item}
with subprocess.Popen(
    ["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
) as git:
    for oid in objects:
        git.stdin.write(oid + b"\n")
        git.stdin.flush()
        _, kind, size = git.stdout.readline().split()
        content = git.stdout.read(int(size))
        assert git.stdout.read(1) == b"\n" and kind == b"blob"
        if pattern.search(content) or any(key in content for key in keys):
            bad = True
    git.stdin.close()
if bad or git.returncode:
    raise SystemExit("Index scan failed or possible secret detected. Stop publication.")
print("Index checked", len(objects), "objects")
