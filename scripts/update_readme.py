#!/usr/bin/env python3
"""Keeps the auto-updated sections of the profile README in sync with GitHub.

Fills the blocks between these markers in README.md:
    <!--START_SECTION:repos-->     ...  <!--END_SECTION:repos-->
    <!--START_SECTION:activity-->  ...  <!--END_SECTION:activity-->
Uses only the Python standard library.
"""
import json, os, re, sys, urllib.request, urllib.error

USER = os.environ.get("GH_USER", "KYusuf07")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
README = os.environ.get("README_PATH", "README.md")
MAX_REPOS = 8
MAX_COMMITS = 5


def api(path):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "profile-readme-updater",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def clean(text, limit):
    text = (text or "").replace("|", "/").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def date_of(iso):
    return (iso or "")[:10]


def replace_section(text, name, body):
    pattern = re.compile(
        rf"(<!--START_SECTION:{name}-->)(.*?)(<!--END_SECTION:{name}-->)", re.S
    )
    if not pattern.search(text):
        print(f"Marker block '{name}' not found in {README}", file=sys.stderr)
        return text
    return pattern.sub(lambda m: f"{m.group(1)}\n{body}\n{m.group(3)}", text)


def main():
    repos = api(f"/users/{USER}/repos?per_page=100&sort=pushed&type=owner")
    repos = [
        r for r in repos
        if not r["fork"] and not r["archived"] and r["name"].lower() != USER.lower()
    ]
    repos.sort(key=lambda r: r["pushed_at"] or "", reverse=True)
    top = repos[:MAX_REPOS]

    rows = ["| Repository | Description | Language | Last push |", "|:--|:--|:--|:--|"]
    for r in top:
        rows.append(
            f"| [**{r['name']}**]({r['html_url']}) "
            f"| {clean(r['description'], 70) or '—'} "
            f"| {r['language'] or '—'} "
            f"| {date_of(r['pushed_at'])} |"
        )
    repo_block = "\n".join(rows)

    lines = []
    for r in top[:MAX_COMMITS]:
        try:
            commits = api(f"/repos/{r['full_name']}/commits?per_page=1")
        except urllib.error.HTTPError:
            continue  # empty repository
        if not commits:
            continue
        c = commits[0]
        msg = clean(c["commit"]["message"].split("\n")[0], 72)
        lines.append(
            f"- 🔨 **[{r['name']}]({r['html_url']})** — {msg} · `{date_of(c['commit']['author']['date'])}`"
        )
    activity_block = "\n".join(lines) if lines else "_No recent commits yet._"

    with open(README, encoding="utf-8") as f:
        text = f.read()
    new = replace_section(text, "repos", repo_block)
    new = replace_section(new, "activity", activity_block)
    if new != text:
        with open(README, "w", encoding="utf-8") as f:
            f.write(new)
        print("README updated")
    else:
        print("No changes")


if __name__ == "__main__":
    main()
