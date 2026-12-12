#!/usr/bin/env python3
"""Keeps the auto-updated sections of the profile README in sync with GitHub.

Fills the blocks between these markers in README.md:
    summary, languages, repos, activity
        <!--START_SECTION:name--> ... <!--END_SECTION:name-->

Every number is derived from the same per-repository data, so a repository's
description, language mix and latest commit always belong together.
Uses only the Python standard library.
"""
import hashlib, json, os, re, sys, urllib.request, urllib.error
from collections import defaultdict

USER = os.environ.get("GH_USER", "KYusuf07")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
README = os.environ.get("README_PATH", "README.md")
SUMMARY_FILE = os.environ.get("GITHUB_STEP_SUMMARY", "")
MAX_REPOS = 10      # rows in the repository table
MAX_COMMITS = 8     # rows in the latest-commits table
MAX_LANGS = 16      # rows in the language table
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
    ".ps1": "PowerShell", ".rb": "Ruby", ".php": "PHP", ".c": "C", ".h": "C",
    ".cpp": "C++", ".cc": "C++", ".hpp": "C++", ".cs": "C#", ".rs": "Rust",
    ".kt": "Kotlin", ".swift": "Swift", ".pl": "Perl", ".lua": "Lua", ".r": "R",
    ".scala": "Scala", ".vue": "Vue", ".sass": "CSS", ".less": "CSS",
    ".md": "Markdown", ".rst": "Markdown",
    ".conf": "Config", ".cfg": "Config", ".properties": "Config", ".env": "Config",
    ".service": "Config", ".repo": "Config",
}
# Binary / generated files that are never counted as "code"
BINARY = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".avif", ".bmp", ".woff", ".woff2",
    ".ttf", ".otf", ".eot", ".pdf", ".zip", ".gz", ".tar", ".tgz", ".jar", ".war", ".ear", ".class",
    ".exe", ".dll", ".so", ".bin", ".mp3", ".mp4", ".mov", ".lock", ".log", ".map", ".pyc",
}
NAMES = {"dockerfile": "Dockerfile", "jenkinsfile": "Groovy", "makefile": "Makefile"}
SKIP_DIRS = ("node_modules/", ".git/", "vendor/", "dist/", "build/", ".terraform/", "site-packages/")
SKIP_FILES = ("package-lock.json", "yarn.lock", ".terraform.lock.hcl", "composer.lock")


# ----------------------------------------------------------------- helpers
COLORS = {
    "Shell": "#89e051", "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "CSS": "#9b6bff",
    "HCL (Terraform)": "#844fba", "YAML": "#e5534b", "JSON": "#f0a030", "HTML": "#e34c26",
    "SQL": "#e38c00", "Jinja": "#c8453a", "Java": "#b07219", "Python": "#3572a5",
    "Dockerfile": "#2496ed", "Go": "#00add8", "XML": "#2f8fd8", "Groovy": "#4298b8",
    "Makefile": "#6ea02d", "TOML": "#b5532b", "INI": "#9aa7b2",
    "PowerShell": "#5391fe", "Ruby": "#cc342d", "PHP": "#8892bf", "C": "#a8b0b8", "C++": "#f34b7d",
    "C#": "#178600", "Rust": "#dea584", "Kotlin": "#a97bff", "Swift": "#f05138", "Perl": "#39a0c4",
    "Lua": "#5c6bc0", "R": "#198ce7", "Scala": "#dc322f", "Vue": "#41b883",
    "Markdown": "#58a6ff", "Config": "#8b949e", "Other": "#6e7681",
}


def _esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _lighten(hexcolor, k=0.2):
    h = hexcolor.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    r, g, b = (int(c + (255 - c) * k) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def language_svg(ranked, grand, files, n_repos):
    """Animated, self-contained SVG card: bars grow in, then a light sweep loops."""
    width, row_h, top = 820, 34, 96
    height = top + len(ranked) * row_h + 22
    track_x, track_w = 200, 430
    top_pct = ranked[0][1] * 100 / grand
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Languages and file types">',
        "<defs>",
        '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0d1117"/><stop offset="1" stop-color="#161b22"/></linearGradient>',
        '<linearGradient id="line" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#a3e635"/><stop offset="1" stop-color="#58a6ff"/></linearGradient>',
        '<linearGradient id="shine" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="0.5" stop-color="#fff" stop-opacity="0.55"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>',
    ]
    rows = []
    for i, (lang, nbytes) in enumerate(ranked):
        color = COLORS.get(lang, "#8b949e")
        out.append(f'<linearGradient id="g{i}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{color}"/><stop offset="1" stop-color="{_lighten(color)}"/></linearGradient>')
        pct = nbytes * 100 / grand
        bw = max(8.0, track_w * pct / top_pct)
        y = top + i * row_h
        d = round(0.15 + i * 0.12, 2)
        out.append(f'<clipPath id="c{i}"><rect x="{track_x}" y="{y + 9}" width="{bw:.1f}" height="12" rx="6"/></clipPath>')
        rows.append(
            f'<g class="row" style="animation-delay:{d}s">'
            f'<circle cx="26" cy="{y + 15}" r="5" fill="{color}"/>'
            f'<text x="42" y="{y + 20}" class="lang">{_esc(lang)}</text>'
            f'<rect x="{track_x}" y="{y + 9}" width="{track_w}" height="12" rx="6" fill="#21262d"/>'
            f'<rect class="bar" x="{track_x}" y="{y + 9}" width="{bw:.1f}" height="12" rx="6" fill="url(#g{i})" style="animation-delay:{d + 0.15}s"/>'
            f'<g clip-path="url(#c{i})"><rect x="{track_x - 90}" y="{y + 9}" width="90" height="12" fill="url(#shine)">'
            f'<animate attributeName="x" from="{track_x - 90}" to="{track_x + bw:.1f}" dur="3.2s" begin="{d + 1.6}s" repeatCount="indefinite"/></rect></g>'
            f'<text x="{track_x + track_w + 18}" y="{y + 20}" class="pct">{pct:.1f}%</text>'
            f'<text x="{width - 24}" y="{y + 20}" class="files" text-anchor="end">{files[lang]} files</text>'
            "</g>"
        )
    out.append("<style>")
    out.append("text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif}")
    out.append(".title{font-size:19px;font-weight:700;fill:#f0f6fc}.sub{font-size:12px;fill:#8b949e}")
    out.append(".lang{font-size:14px;font-weight:600;fill:#e6edf3}.pct{font-size:13px;font-weight:700;fill:#f0f6fc}.files{font-size:12px;fill:#8b949e}")
    out.append(".row{opacity:0;animation:rise .6s ease-out forwards}")
    out.append("@keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:translateY(0)}}")
    out.append(".bar{transform-box:fill-box;transform-origin:left center;transform:scaleX(0);animation:grow 1.1s cubic-bezier(.2,.8,.2,1) forwards}")
    out.append("@keyframes grow{to{transform:scaleX(1)}}")
    out.append("</style></defs>")
    out.append(f'<rect width="{width}" height="{height}" rx="14" fill="url(#bg)" stroke="#30363d"/>')
    out.append('<text x="24" y="38" class="title">Languages &amp; File Types</text>')
    out.append(f'<text x="24" y="58" class="sub">{len(ranked)} languages  ·  {sum(files.values())} files  ·  {n_repos} repositories  ·  updated automatically</text>')
    out.append('<rect x="24" y="70" width="772" height="2" rx="1" fill="url(#line)" opacity="0.8"/>')
    out.extend(rows)
    out.append("</svg>")
    return "\n".join(out)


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
    if ".min." in name:
        return None
    dot = name.rfind(".")
    if dot in (-1, 0):
        return None            # no extension (LICENSE etc.) or a plain dotfile
    ext = name[dot:]
    if ext in EXT:
        return EXT[ext]
    if ext in BINARY:
        return None
    return "Other"             # any other file type still shows up automatically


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
        table_md = "\n".join(rows)
        svg = language_svg(ranked, grand, tot_files, len(repos))
        assets = os.path.join(os.path.dirname(os.path.abspath(README)), "assets")
        os.makedirs(assets, exist_ok=True)
        with open(os.path.join(assets, "languages.svg"), "w", encoding="utf-8") as f:
            f.write(svg)
        ver = hashlib.md5(svg.encode()).hexdigest()[:8]
        raw = f"https://raw.githubusercontent.com/{USER}/{USER}/main/assets/languages.svg?v={ver}"
        languages_block = (
            f'<p align="center"><img src="{raw}" alt="Languages and file types" width="100%" /></p>\n\n'
            f"<details>\n<summary>View as a table</summary>\n\n{table_md}\n\n</details>"
        )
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
