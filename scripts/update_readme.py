#!/usr/bin/env python3
"""Keeps the auto-updated sections of the profile README in sync with GitHub.

Fills the blocks between these markers in README.md:
    summary, languages, repos, activity
        <!--START_SECTION:name--> ... <!--END_SECTION:name-->

Every number is derived from the same per-repository data, so a repository's
description, language mix and latest commit always belong together.
Uses only the Python standard library.
"""
import json, os, re, sys, urllib.request, urllib.error
from collections import defaultdict

USER = os.environ.get("GH_USER", "KYusuf07")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
README = os.environ.get("README_PATH", "README.md")
SUMMARY_FILE = os.environ.get("GITHUB_STEP_SUMMARY", "")
MAX_REPOS = 10      # rows in the repository table
MAX_COMMITS = 8     # rows in the latest-commits table
MAX_LANGS = 14      # rows in the language table
BAR_WIDTH = 20
MAX_FILE_BYTES = 20_000   # one file counts for at most 20 KB (stops huge data dumps skewing the mix)

# File extension -> language. Counts YAML, JSON, Dockerfiles, etc., which
# GitHub's own language card ignores.
EXT = {
    ".sh": "Shell", ".bash": "Shell",
    ".tf": "HCL (Terraform)", ".tfvars": "HCL (Terraform)", ".hcl": "HCL (Terraform)",
    ".yml": "YAML", ".yaml": "YAML",
    ".j2": "Jinja", ".jinja": "Jinja", ".jinja2": "Jinja",
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript",
    ".py": "Python",
    ".html": "HTML", ".htm": "HTML",
    ".css": "CSS", ".scss": "CSS",
    ".json": "JSON",
    ".sql": "SQL",
    ".go": "Go", ".java": "Java", ".groovy": "Groovy",
    ".xml": "XML", ".toml": "TOML", ".ini": "INI",
    ".dockerfile": "Dockerfile",
}
NAMES = {"dockerfile": "Dockerfile", "jenkinsfile": "Groovy", "makefile": "Makefile"}
SKIP_DIRS = ("node_modules/", ".git/", "vendor/", "dist/", "build/", ".terraform/", "site-packages/")
SKIP_FILES = ("package-lock.json", "yarn.lock", ".terraform.lock.hcl", "composer.lock")


# ----------------------------------------------------------------- helpers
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


def paged(path):
    out, page = [], 1
    while page <= 10:
        sep = "&" if "?" in path else "?"
        chunk = api(f"{path}{sep}page={page}")
        out.extend(chunk)
        if len(chunk) < 100:
            break
        page += 1
    return out


def clean(text, limit):
    text = (text or "").replace("|", "/").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def day(iso):
    return (iso or "")[:10]


def language_of(path):
    low = path.lower()
    if any(d in low for d in SKIP_DIRS):
        return None
    name = low.rsplit("/", 1)[-1]
    if name in SKIP_FILES:
        return None
    if name in NAMES:
        return NAMES[name]
    dot = name.rfind(".")
    return EXT.get(name[dot:]) if dot != -1 else None


def analyse(repo):
    """Language mix of ONE repository (bytes and file counts)."""
    size, files = defaultdict(int), defaultdict(int)
    branch = repo.get("default_branch") or "main"
    try:
        tree = api(f"/repos/{repo['full_name']}/git/trees/{branch}?recursive=1")
    except urllib.error.HTTPError:
        return size, files  # empty repository or no access
    for item in tree.get("tree", []):
        if item.get("type") != "blob":
            continue
        lang = language_of(item["path"])
        if lang:
            size[lang] += min(item.get("size", 0) or 1, MAX_FILE_BYTES)
            files[lang] += 1
    return size, files


def latest_commit(repo):
    try:
        commits = api(f"/repos/{repo['full_name']}/commits?per_page=1")
    except urllib.error.HTTPError:
        return None  # empty repository
    if not commits:
        return None
    c = commits[0]
    return {
        "date": c["commit"]["author"]["date"],
        "sha": c["sha"][:7],
        "url": c["html_url"],
        "message": c["commit"]["message"].split("\n")[0],
    }


def stack_of(size):
    total = sum(size.values())
    if not total:
        return "—"
    top = sorted(size.items(), key=lambda kv: kv[1], reverse=True)
    names = [n for n, b in top if b * 100 / total >= 5][:3] or [top[0][0]]
    return " · ".join(names)


def replace_section(text, name, body):
    pattern = re.compile(
        rf"(<!--START_SECTION:{name}-->)(.*?)(<!--END_SECTION:{name}-->)", re.S
    )
    if not pattern.search(text):
        print(f"Marker block '{name}' not found in {README}", file=sys.stderr)
        return text
    return pattern.sub(lambda m: f"{m.group(1)}\n{body}\n{m.group(3)}", text)


# ------------------------------------------------------------------- main
def main():
    all_repos = paged(f"/users/{USER}/repos?per_page=100&type=owner&sort=pushed")
    repos = [
        r for r in all_repos
        if not r["fork"] and not r["archived"] and r["name"].lower() != USER.lower()
    ]
    if not repos:
        print("No repositories returned by the API; leaving README untouched.", file=sys.stderr)
        return
    repos.sort(key=lambda r: r["pushed_at"] or "", reverse=True)

    # One pass per repository: everything below is built from this data.
    info = {}
    for r in repos:
        size, files = analyse(r)
        info[r["name"]] = {"repo": r, "size": size, "files": files, "commit": latest_commit(r)}

    # ---- overall language mix
    tot_size, tot_files = defaultdict(int), defaultdict(int)
    for d in info.values():
        for lang, b in d["size"].items():
            tot_size[lang] += b
        for lang, n in d["files"].items():
            tot_files[lang] += n
    grand = sum(tot_size.values())

    if grand:
        rows = ["| Language | Share | Usage | Files |", "|:--|:--|--:|--:|"]
        ranked = sorted(tot_size.items(), key=lambda kv: kv[1], reverse=True)[:MAX_LANGS]
        for lang, b in ranked:
            pct = b * 100 / grand
            filled = max(1, round(pct / 100 * BAR_WIDTH))
            bar = "▰" * filled + "▱" * (BAR_WIDTH - filled)
            rows.append(f"| **{lang}** | `{bar}` | {pct:.1f}% | {tot_files[lang]} |")
        languages_block = "\n".join(rows)
        top_lang = f"{ranked[0][0]} ({ranked[0][1] * 100 / grand:.0f}%)"
    else:
        languages_block, top_lang = "_No language data yet._", "—"

    # ---- at a glance
    last = repos[0]
    summary_block = "\n".join([
        "| 📦 Repositories | 💻 Languages | 📄 Files analysed | 🕒 Last push | ⭐ Top language |",
        "|:-:|:-:|:-:|:-:|:-:|",
        f"| **{len(repos)}** | **{len(tot_size)}** | **{sum(tot_files.values())}** "
        f"| `{day(last['pushed_at'])}` · [{last['name']}]({last['html_url']}) | **{top_lang}** |",
    ])

    # ---- repositories (description, GitHub language and real stack belong together)
    rows = ["| Repository | Description | Stack | Last push |", "|:--|:--|:--|:--:|"]
    for r in repos[:MAX_REPOS]:
        d = info[r["name"]]
        rows.append(
            f"| [**{r['name']}**]({r['html_url']}) "
            f"| {clean(r['description'], 70) or '—'} "
            f"| {stack_of(d['size'])} "
            f"| `{day(r['pushed_at'])}` |"
        )
    repo_block = "\n".join(rows)

    # ---- latest commits across ALL repos, newest first
    commits = [(d["commit"], d["repo"]) for d in info.values() if d["commit"]]
    commits.sort(key=lambda cr: cr[0]["date"], reverse=True)
    rows = ["| Date | Repository | Commit | Message |", "|:--:|:--|:--:|:--|"]
    for c, r in commits[:MAX_COMMITS]:
        rows.append(
            f"| `{day(c['date'])}` | [**{r['name']}**]({r['html_url']}) "
            f"| [`{c['sha']}`]({c['url']}) | {clean(c['message'], 70)} |"
        )
    activity_block = "\n".join(rows) if commits else "_No commits yet._"

    # ---- validation (printed in the Actions log)
    assert sum(tot_files.values()) == sum(sum(d["files"].values()) for d in info.values())
    assert all(r["name"] in info for r in repos[:MAX_REPOS])
    print(f"Validated {len(repos)} repositories, {len(tot_size)} languages, "
          f"{sum(tot_files.values())} files, {len(commits)} latest commits.")

    # ---- human-readable report on the workflow run page
    if SUMMARY_FILE:
        lines = [f"## Profile update report for {USER}", "",
                 "| Repository | Stack | Files | Latest commit |", "|:--|:--|--:|:--|"]
        for name, d in info.items():
            c = d["commit"]
            lines.append(
                f"| {name} | {stack_of(d['size'])} | {sum(d['files'].values())} "
                f"| {('`' + c['sha'] + '` ' + day(c['date']) + ' ' + clean(c['message'], 50)) if c else '—'} |"
            )
        with open(SUMMARY_FILE, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    with open(README, encoding="utf-8") as f:
        text = f.read()
    new = text
    for name, body in (("summary", summary_block), ("languages", languages_block),
                       ("repos", repo_block), ("activity", activity_block)):
        new = replace_section(new, name, body)
    if new != text:
        with open(README, "w", encoding="utf-8") as f:
            f.write(new)
        print("README updated")
    else:
        print("No changes")


if __name__ == "__main__":
    main()
