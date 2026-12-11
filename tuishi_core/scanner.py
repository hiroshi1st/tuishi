"""Smart app scanner: local binary/README metadata, official site/GitHub/GitLab lookup, and per-app dependency installer."""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

import httpx

from .discovery import AppEntry
from .storage import dir_size_bytes, record_installed_requirement

_REPO_URL_RE = re.compile(
    r"https?://(?:github\.com|gitlab\.com|codeberg\.org)/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
_ANY_URL_RE = re.compile(r"https?://[A-Za-z0-9_.-]+\.[A-Za-z]{2,}(?:/[A-Za-z0-9_./?=&%+-]*)?")
_PIP_PKG_RE = re.compile(r"^([A-Za-z0-9_.-]+)")

# Generic library/framework URLs found inside Rust/Go binaries that are NOT the app itself.
_NOISE_REPOS: frozenset[str] = frozenset(
    {
        "clap-rs/clap",
        "ratatui/ratatui",
        "ratatui-org/ratatui",
        "benjajaja/ratatui-image",
        "ratatui/ratatui-image",
        "charmbracelet/bubbletea",
        "charmbracelet/bubbles",
        "charmbracelet/lipgloss",
        "spf13/cobra",
        "tokio-rs/tokio",
        "serde-rs/serde",
        "jdecked/twemoji",
        "rothgar/awesome-tuis",
        "dtolnay/anyhow",
        "dtolnay/thiserror",
        "BurntSushi/ripgrep",
        "rust-lang/rust",
        "golang/go",
    }
)

_NOISE_DOMAINS: tuple[str, ...] = (
    "w3.org",
    "schemas.microsoft.com",
    "schemas.openxmlformats.org",
    "apache.org",
    "opensource.org",
    "creativecommons.org",
    "rust-lang.org",
    "docs.rs",
    "crates.io",
    "golang.org",
    "pkg.go.dev",
    "python.org",
    "pypi.org",
    "shields.io",
    "img.shields.io",
    "badgen.net",
    "example.com",
    "localhost",
    "127.0.0.1",
)

# Known external CLI tools that apps frequently depend on + install metadata.
KNOWN_TOOL_DEFS: dict[str, dict[str, str]] = {
    "mpv": {
        "pattern": r"(?:requires?|needs?|dependencies?|install|playback|video|media|audio|player)[\s\S]{0,160}\bmpv(?:\.exe)?\b|\bmpv(?:\.exe)?\b[\s\S]{0,80}(?:required|needed|installed|in path)",
        "winget": "mpv.net",
        "brew": "mpv",
        "apt": "mpv",
        "github_release": "shinchiro/mpv-winbuild-cmake",
        "asset_match": "mpv-x86_64",
    },
    "ffmpeg": {
        "pattern": r"(?:requires?|needs?|dependencies?|install|convert|audio|video)[\s\S]{0,160}\bffmpeg(?:\.exe)?\b|\bffmpeg(?:\.exe)?\b[\s\S]{0,80}(?:required|needed|installed|in path)",
        "winget": "Gyan.FFmpeg",
        "brew": "ffmpeg",
        "apt": "ffmpeg",
        "github_release": "BtbN/FFmpeg-Builds",
        "asset_match": "win64-gpl.zip",
    },
    "yt-dlp": {
        "pattern": r"\byt-dlp(?:\.exe)?\b",
        "winget": "yt-dlp.yt-dlp",
        "brew": "yt-dlp",
        "apt": "yt-dlp",
        "direct_url": "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe",
    },
    "chafa": {
        "pattern": r"(?:requires?|needs?|dependencies?|image|preview)[\s\S]{0,120}\bchafa(?:\.exe)?\b",
        "winget": "hpjansson.Chafa",
        "brew": "chafa",
        "apt": "chafa",
    },
    "docker": {
        "pattern": r"(?:requires?|needs?|dependencies?|docker\s+daemon|connect\s+to\s+docker)[\s\S]{0,120}\bdocker\b",
        "winget": "Docker.DockerDesktop",
        "brew": "docker",
        "apt": "docker.io",
    },
    "git": {
        "pattern": r"(?:requires?|needs?|dependencies?|must\s+have)[\s\S]{0,120}\bgit\b",
        "winget": "Git.Git",
        "brew": "git",
        "apt": "git",
    },
    "curl": {
        "pattern": r"(?:requires?|needs?|dependencies?)[\s\S]{0,100}\bcurl(?:\.exe)?\b",
        "winget": "cURL.cURL",
        "brew": "curl",
        "apt": "curl",
    },
    "node": {
        "pattern": r"(?:requires?|needs?|dependencies?)[\s\S]{0,120}\bnode(?:\.js|js)?\b",
        "winget": "OpenJS.NodeJS.LTS",
        "brew": "node",
        "apt": "nodejs",
    },
}


@dataclass
class RequirementSpec:
    """Single discovered dependency for an app."""

    name: str
    kind: Literal["pip", "tool"]
    installed: bool
    source: str
    install_hint: str
    download_url: str | None = None
    winget_id: str | None = None
    size_bytes: int | None = None
    size_estimated: bool = False


KNOWN_REQ_ESTIMATE_MB: dict[str, float] = {
    "mpv": 95.0,
    "ffmpeg": 140.0,
    "yt-dlp": 18.0,
    "chafa": 8.0,
    "docker": 580.0,
    "git": 310.0,
    "curl": 12.0,
    "node": 90.0,
    "rich": 4.5,
    "textual": 14.0,
    "httpx": 2.5,
    "aiohttp": 6.0,
    "pydantic": 9.0,
    "numpy": 38.0,
    "pillow": 16.0,
    "psutil": 2.5,
    "pypdf": 3.0,
    "openai": 6.5,
    "anthropic": 5.0,
    "google-genai": 7.0,
    "pyyaml": 1.2,
    "requests": 2.0,
    "click": 1.5,
}

_NET_SIZE_CACHE: dict[str, int] = {}


@dataclass
class AppScanResult:
    """Full scan report for a single tuishi-apps or external app."""

    app: AppEntry
    official_url: str | None = None
    repo_url: str | None = None
    summary: str = ""
    info_source: str = "not_found"  # "github" | "gitlab" | "official_site" | "local_files" | "not_found"
    requirements: list[RequirementSpec] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def found_any_info(self) -> bool:
        return bool(self.official_url or self.repo_url or self.requirements or self.summary)

    @property
    def missing_requirements(self) -> list[RequirementSpec]:
        return [r for r in self.requirements if not r.installed]

    @property
    def all_installed(self) -> bool:
        return len(self.missing_requirements) == 0

    @property
    def missing_size_bytes(self) -> int:
        return sum(r.size_bytes or 0 for r in self.missing_requirements)

    @property
    def installed_size_bytes(self) -> int:
        return sum(r.size_bytes or 0 for r in self.requirements if r.installed)


def _norm_token(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def is_pip_installed(pkg_name: str, app_dir: Path) -> bool:
    """Check if a Python package is available globally or inside app_dir/.deps/py."""
    norm = pkg_name.lower().replace("_", "-")
    try:
        importlib.metadata.version(pkg_name)
        return True
    except importlib.metadata.PackageNotFoundError:
        pass
    py_deps = app_dir / ".deps" / "py"
    if py_deps.is_dir():
        for dist in py_deps.glob("*.dist-info"):
            dname = dist.name.lower().split("-", 1)[0].replace("_", "-")
            if dname == norm:
                return True
        if (py_deps / pkg_name.replace("-", "_")).is_dir():
            return True
    return False


def is_tool_installed(tool_name: str, app_dir: Path) -> bool:
    """Check if a CLI tool exists in app_dir, app_dir/.deps/bin, or system PATH."""
    candidates = [tool_name]
    if os.name == "nt" and not tool_name.lower().endswith(".exe"):
        candidates.append(f"{tool_name}.exe")

    for base in (app_dir, app_dir / ".deps" / "bin"):
        if base.is_dir():
            for c in candidates:
                if (base / c).is_file():
                    return True
    return shutil.which(tool_name) is not None


def _measure_installed_pip_bytes(pkg_name: str, app_dir: Path | None) -> int | None:
    norm = pkg_name.lower().replace("_", "-")
    try:
        dist = importlib.metadata.distribution(pkg_name)
        files = dist.files or []
        if 0 < len(files) <= 2500:
            total = 0
            for f in files:
                try:
                    p = Path(f.locate())
                    if p.is_file():
                        total += p.stat().st_size
                except OSError:
                    continue
            if total > 0:
                return total
    except importlib.metadata.PackageNotFoundError:
        pass

    if app_dir is not None:
        py_deps = app_dir / ".deps" / "py"
        if py_deps.is_dir():
            mod_dir = py_deps / pkg_name.replace("-", "_")
            if mod_dir.is_dir():
                sz = dir_size_bytes(mod_dir)
                if sz > 0:
                    return sz
            for dist_dir in py_deps.glob("*.dist-info"):
                if dist_dir.name.lower().split("-", 1)[0].replace("_", "-") == norm:
                    rec = dist_dir / "RECORD"
                    if rec.is_file():
                        total = 0
                        for line in rec.read_text(encoding="utf-8", errors="ignore").splitlines():
                            rel = line.split(",", 1)[0].strip()
                            if rel and not rel.startswith(".."):
                                fp = py_deps / rel
                                if fp.is_file():
                                    try:
                                        total += fp.stat().st_size
                                    except OSError:
                                        pass
                        if total > 0:
                            return total
    return None


def _measure_installed_tool_bytes(tool_name: str, app_dir: Path | None) -> tuple[int | None, bool]:
    candidates = [tool_name]
    if os.name == "nt" and not tool_name.lower().endswith(".exe"):
        candidates.append(f"{tool_name}.exe")

    if app_dir is not None:
        deps_bin = app_dir / ".deps" / "bin"
        if deps_bin.is_dir():
            for c in candidates:
                if (deps_bin / c).is_file():
                    # If isolated in app/.deps/bin, include companion DLLs in deps_bin when single-tool, else binary size
                    exes = list(deps_bin.glob("*.exe"))
                    if len(exes) <= 2:
                        sz = dir_size_bytes(deps_bin)
                        if sz > 0:
                            return sz, False
                    return (deps_bin / c).stat().st_size, False
        for c in candidates:
            if (app_dir / c).is_file():
                return (app_dir / c).stat().st_size, False

    which_path = shutil.which(tool_name)
    if which_path:
        wp = Path(which_path)
        try:
            bin_size = wp.stat().st_size
            # Tiny WinGet/Scoop shims (< 250 KB) under WindowsApps/Links underestimate the real tool footprint.
            if bin_size < 250 * 1024 and tool_name.lower() in KNOWN_REQ_ESTIMATE_MB:
                return int(KNOWN_REQ_ESTIMATE_MB[tool_name.lower()] * 1024 * 1024), True
            return bin_size, False
        except OSError:
            pass

    est_mb = KNOWN_REQ_ESTIMATE_MB.get(tool_name.lower())
    if est_mb:
        return int(est_mb * 1024 * 1024), True
    return None, False


def estimate_requirement_size(
    req: RequirementSpec,
    app_dir: Path | None = None,
    *,
    allow_network: bool = True,
) -> tuple[int | None, bool]:
    """Return (size_bytes, is_approximate) for an installed or missing requirement."""
    key_low = req.name.lower()
    if req.installed:
        if req.kind == "pip":
            measured = _measure_installed_pip_bytes(req.name, app_dir)
            if measured is not None:
                return measured, False
        else:
            measured, approx = _measure_installed_tool_bytes(req.name, app_dir)
            if measured is not None:
                return measured, approx

    # Missing requirement (or fallback): check cached network probe then curated estimate table
    cache_key = f"{req.kind}:{key_low}"
    if cache_key in _NET_SIZE_CACHE:
        return _NET_SIZE_CACHE[cache_key], True

    if allow_network and not req.installed:
        try:
            if req.kind == "pip":
                with httpx.Client(timeout=2.5, follow_redirects=True) as client:
                    r = client.get(f"https://pypi.org/pypi/{req.name}/json")
                    if r.status_code == 200:
                        urls = r.json().get("urls", [])
                        sizes = [int(u.get("size", 0)) for u in urls if u.get("size")]
                        if sizes:
                            est = int(max(sizes) * 2.5)
                            _NET_SIZE_CACHE[cache_key] = est
                            return est, True
            elif req.download_url and req.download_url.startswith("http"):
                with httpx.Client(timeout=2.5, follow_redirects=True) as client:
                    hr = client.head(req.download_url)
                    cl = int(hr.headers.get("content-length", "0") or 0)
                    if cl > 0:
                        _NET_SIZE_CACHE[cache_key] = cl
                        return cl, True
        except Exception:
            pass

    est_mb = KNOWN_REQ_ESTIMATE_MB.get(key_low)
    if est_mb is not None:
        return int(est_mb * 1024 * 1024), True
    if req.kind == "pip":
        return 3 * 1024 * 1024, True
    return None, False


def _populate_requirement_sizes(result: AppScanResult, *, allow_network: bool = True) -> None:
    for req in result.requirements:
        sz, approx = estimate_requirement_size(req, result.app.directory, allow_network=allow_network)
        req.size_bytes = sz
        req.size_estimated = approx


def refresh_result_status(result: AppScanResult) -> None:
    """Re-evaluate installed status and sizes for every requirement in an AppScanResult."""
    for req in result.requirements:
        if req.kind == "pip":
            req.installed = is_pip_installed(req.name, result.app.directory)
        else:
            req.installed = is_tool_installed(req.name, result.app.directory)
    _populate_requirement_sizes(result, allow_network=False)


def _extract_local_metadata(app: AppEntry) -> tuple[list[str], list[str], str, list[RequirementSpec]]:
    """Inspect READMEs, requirements.txt, manifests, and binary strings locally."""
    app_dir = app.directory
    repo_urls: list[str] = []
    other_urls: list[str] = []
    doc_texts: list[str] = []
    reqs: list[RequirementSpec] = []
    seen_req_keys: set[tuple[str, str]] = set()

    def add_req(req: RequirementSpec) -> None:
        key = (req.kind, req.name.lower())
        if key not in seen_req_keys:
            seen_req_keys.add(key)
            reqs.append(req)

    # 1. Inspect text files up to depth 2
    text_exts = {".md", ".txt", ".toml", ".json", ".yaml", ".yml", ".cfg", ".ini"}
    if app_dir.is_dir():
        for root, dirs, files in os.walk(app_dir):
            rel = Path(root).relative_to(app_dir)
            if len(rel.parts) >= 2:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if d not in {".git", ".venv", "venv", "__pycache__", ".deps", ".config", ".state"}]
            for fname in files:
                fpath = Path(root) / fname
                low = fname.lower()
                if low == "requirements.txt":
                    try:
                        for raw_line in fpath.read_text(encoding="utf-8", errors="ignore").splitlines():
                            line = raw_line.split("#", 1)[0].strip()
                            if not line or line.startswith("-"):
                                continue
                            m = _PIP_PKG_RE.match(line)
                            if m:
                                pkg = m.group(1)
                                add_req(
                                    RequirementSpec(
                                        name=pkg,
                                        kind="pip",
                                        installed=is_pip_installed(pkg, app_dir),
                                        source="requirements.txt",
                                        install_hint=f"pip install {line}",
                                        download_url=f"https://pypi.org/project/{pkg}/",
                                    )
                                )
                    except OSError:
                        pass
                elif fpath.suffix.lower() in text_exts or low in {"readme", "license"}:
                    try:
                        if fpath.stat().st_size <= 256 * 1024:
                            txt = fpath.read_text(encoding="utf-8", errors="ignore")
                            if "readme" in low or low in {"pyproject.toml", "cargo.toml", "package.json"}:
                                doc_texts.append(txt)
                            for m in _REPO_URL_RE.finditer(txt):
                                clean = f"{m.group(0).rstrip('/.')}"
                                if clean.endswith(".git"):
                                    clean = clean[:-4]
                                repo_urls.append(clean)
                            for m in _ANY_URL_RE.finditer(txt):
                                u = m.group(0).rstrip(".,);\"'")
                                if not any(nd in u.lower() for nd in _NOISE_DOMAINS):
                                    other_urls.append(u)
                    except OSError:
                        pass

    # 2. Scan executable binary bytes (capped head/tail chunks so GIL stays responsive for UI animations)
    if app.executable and app.executable.is_file() and app.executable.suffix.lower() in {".exe", ""}:
        try:
            size = app.executable.stat().st_size
            with open(app.executable, "rb") as fh:
                if size <= 4 * 1024 * 1024:
                    blob = fh.read()
                else:
                    blob = fh.read(2 * 1024 * 1024)
                    fh.seek(max(0, size - 2 * 1024 * 1024))
                    blob += fh.read()
            for m in re.finditer(rb"https?://(?:github\.com|gitlab\.com|codeberg\.org)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", blob):
                u = m.group(0).decode("ascii", errors="ignore").rstrip("/.")
                if u.endswith(".git"):
                    u = u[:-4]
                repo_urls.append(u)
        except OSError:
            pass

    combined_doc = "\n".join(doc_texts)
    for req in _extract_tool_reqs_from_text(combined_doc, app_dir, source="local_docs"):
        add_req(req)

    # Deduplicate while ranking URLs matching the app name first
    app_tok = _norm_token(app.name)
    folder_tok = _norm_token(app.folder_name)

    def url_score(url: str) -> int:
        low = url.lower()
        m = _REPO_URL_RE.search(url)
        if m:
            slug = f"{m.group(1)}/{m.group(2)}"
            if slug.lower() in {nr.lower() for nr in _NOISE_REPOS}:
                return -100
            repo_tok = _norm_token(m.group(2))
            if repo_tok == app_tok or repo_tok == folder_tok:
                return 200
            if app_tok and (app_tok in repo_tok or repo_tok in app_tok):
                return 140
            return 20
        return 10

    ranked_repos = sorted(dict.fromkeys(repo_urls), key=url_score, reverse=True)
    ranked_other = list(dict.fromkeys(other_urls))
    summary = ""
    for line in combined_doc.splitlines():
        s = line.strip().lstrip("#").strip()
        if len(s) >= 18 and not s.startswith(("```", "http", "![", "[![")):
            summary = s[:180]
            break
    return ranked_repos, ranked_other, summary, reqs


def _tool_install_hint(tool_name: str, meta: dict[str, str]) -> str:
    if os.name == "nt":
        return f"winget:{meta['winget']}" if meta.get("winget") else tool_name
    if sys.platform == "darwin":
        return f"brew install {meta['brew']}" if meta.get("brew") else tool_name
    if meta.get("apt"):
        return f"apt:{meta['apt']} / pacman:{meta['apt']}"
    return tool_name


def _extract_tool_reqs_from_text(text: str, app_dir: Path, source: str) -> list[RequirementSpec]:
    if not text:
        return []
    out: list[RequirementSpec] = []
    for tool_name, meta in KNOWN_TOOL_DEFS.items():
        if re.search(meta["pattern"], text, re.IGNORECASE):
            out.append(
                RequirementSpec(
                    name=tool_name,
                    kind="tool",
                    installed=is_tool_installed(tool_name, app_dir),
                    source=source,
                    install_hint=_tool_install_hint(tool_name, meta),
                    download_url=meta.get("direct_url"),
                    winget_id=meta.get("winget"),
                )
            )
    return out


def _repo_matches_app(repo_name: str, app: AppEntry) -> bool:
    rt = _norm_token(repo_name)
    at = _norm_token(app.name)
    ft = _norm_token(app.folder_name)
    if not rt or not at:
        return False
    return rt == at or rt == ft or (len(at) >= 4 and (at in rt or rt in at))


def _fetch_github_repo(owner: str, repo: str, client: httpx.Client) -> tuple[dict | None, str]:
    info = None
    readme = ""
    try:
        r = client.get(f"https://api.github.com/repos/{owner}/{repo}")
        if r.status_code == 200:
            info = r.json()
    except Exception:
        pass
    branch = (info or {}).get("default_branch") or "HEAD"
    for br in dict.fromkeys([branch, "main", "master"]):
        for fname in ("README.md", "readme.md", "README.rst"):
            try:
                rr = client.get(f"https://raw.githubusercontent.com/{owner}/{repo}/{br}/{fname}")
                if rr.status_code == 200 and rr.text.strip():
                    return info, rr.text[:65536]
            except Exception:
                continue
    return info, readme


def scan_single_app(app: AppEntry, *, allow_network: bool = True) -> AppScanResult:
    """Scan one AppEntry locally and optionally enrich via official repo/website."""
    ranked_repos, other_urls, local_summary, local_reqs = _extract_local_metadata(app)
    res = AppScanResult(
        app=app,
        summary=local_summary,
        requirements=list(local_reqs),
    )

    # Check if top local repo actually belongs to this app
    matched_local_repo: str | None = None
    for u in ranked_repos:
        m = _REPO_URL_RE.match(u)
        if m and _repo_matches_app(m.group(2), app):
            matched_local_repo = u
            break

    if matched_local_repo:
        res.repo_url = matched_local_repo
        res.info_source = "local_files"
    elif other_urls:
        res.official_url = other_urls[0]
        res.info_source = "local_files"
    elif local_reqs or local_summary:
        res.info_source = "local_files"

    if not allow_network:
        return res

    seen_reqs = {(r.kind, r.name.lower()) for r in res.requirements}

    def merge_reqs(new_reqs: list[RequirementSpec]) -> None:
        for req in new_reqs:
            k = (req.kind, req.name.lower())
            if k not in seen_reqs:
                seen_reqs.add(k)
                res.requirements.append(req)

    try:
        with httpx.Client(
            timeout=4.5,
            follow_redirects=True,
            headers={"User-Agent": "tuishi-scanner/1.0", "Accept": "application/vnd.github+json"},
        ) as client:
            gh_owner = gh_repo = None
            if matched_local_repo and "github.com/" in matched_local_repo.lower():
                m = _REPO_URL_RE.match(matched_local_repo)
                if m:
                    gh_owner, gh_repo = m.group(1), m.group(2)

            # Fallback: search GitHub when no local repo matched the app name
            if gh_owner is None and app.folder_name != "terminal":
                query_name = app.name.replace(" ", "-")
                try:
                    sr = client.get(
                        "https://api.github.com/search/repositories",
                        params={"q": f"{query_name} in:name", "sort": "stars", "per_page": 5},
                    )
                    if sr.status_code == 200:
                        items = sr.json().get("items", [])
                        for it in items:
                            rname = str(it.get("name", ""))
                            if _repo_matches_app(rname, app):
                                full_name = str(it.get("full_name", ""))
                                if "/" in full_name:
                                    gh_owner, gh_repo = full_name.split("/", 1)
                                    res.repo_url = str(it.get("html_url") or "")
                                    if it.get("homepage"):
                                        res.official_url = str(it["homepage"])
                                    if it.get("description") and not res.summary:
                                        res.summary = str(it["description"])
                                    res.info_source = "github"
                                    break
                except Exception:
                    pass

            if gh_owner and gh_repo:
                info, readme = _fetch_github_repo(gh_owner, gh_repo, client)
                if info:
                    res.repo_url = str(info.get("html_url") or res.repo_url or f"https://github.com/{gh_owner}/{gh_repo}")
                    if info.get("homepage") and not res.official_url:
                        res.official_url = str(info["homepage"])
                    if info.get("description"):
                        res.summary = str(info["description"])
                    res.info_source = "github"
                if readme:
                    merge_reqs(_extract_tool_reqs_from_text(readme, app.directory, source="github_readme"))
                    # Also parse pip install commands from README
                    for pm in re.finditer(r"pip\s+install\s+([A-Za-z0-9_. \t-]+)", readme):
                        for tok in pm.group(1).split():
                            if tok.startswith("-") or tok in {"-r", "requirements.txt", "."}:
                                break
                            pkg = tok.strip(",;")
                            if pkg and len(pkg) <= 40:
                                merge_reqs(
                                    [
                                        RequirementSpec(
                                            name=pkg,
                                            kind="pip",
                                            installed=is_pip_installed(pkg, app.directory),
                                            source="github_readme",
                                            install_hint=f"pip install {pkg}",
                                            download_url=f"https://pypi.org/project/{pkg}/",
                                        )
                                    ]
                                )
                    res.info_source = "github"
            elif res.official_url and res.official_url.startswith("http"):
                try:
                    wr = client.get(res.official_url)
                    if wr.status_code == 200 and wr.text:
                        title_m = re.search(r"<title[^>]*>(.*?)</title>", wr.text, re.I | re.S)
                        if title_m and not res.summary:
                            res.summary = re.sub(r"\s+", " ", title_m.group(1)).strip()[:160]
                        merge_reqs(_extract_tool_reqs_from_text(wr.text[:65536], app.directory, source="official_site"))
                        res.info_source = "official_site"
                except Exception:
                    pass
    except Exception:
        pass

    if not res.found_any_info:
        res.info_source = "not_found"
    _populate_requirement_sizes(res, allow_network=allow_network)
    return res


def scan_all_apps(
    tuishi_apps: list[AppEntry],
    os_apps: list[AppEntry],
    *,
    allow_network: bool = True,
    max_workers: int = 6,
) -> list[AppScanResult]:
    """Scan all tuishi-apps and external OS apps concurrently."""
    all_entries = [*tuishi_apps, *os_apps]
    results_map: dict[str, AppScanResult] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(scan_single_app, entry, allow_network=allow_network): entry for entry in all_entries}
        for fut in as_completed(future_map):
            entry = future_map[fut]
            try:
                results_map[entry.id] = fut.result()
            except Exception as exc:
                results_map[entry.id] = AppScanResult(app=entry, notes=[str(exc)])
    return [results_map[e.id] for e in all_entries if e.id in results_map]


def _record_app_dep_path(app_dir: Path, *, extra_path: Path | None = None, python_path: Path | None = None) -> None:
    """Persist per-app dependency PATH/PYTHONPATH into .tuishi_deps.json for automatic injection."""
    manifest_path = app_dir / ".tuishi_deps.json"
    data: dict[str, list[str]] = {"extra_paths": [], "python_paths": []}
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data["extra_paths"] = list(loaded.get("extra_paths", []))
                data["python_paths"] = list(loaded.get("python_paths", []))
        except (OSError, ValueError):
            pass

    if extra_path is not None:
        s = str(extra_path.resolve())
        if s not in data["extra_paths"]:
            data["extra_paths"].append(s)
    if python_path is not None:
        s = str(python_path.resolve())
        if s not in data["python_paths"]:
            data["python_paths"].append(s)

    manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _download_github_release_exe(repo_slug: str, asset_match: str, dest_bin_dir: Path, log_cb: Callable[[str], None]) -> Path | None:
    """Download a portable Windows binary or zip from a GitHub latest release into dest_bin_dir."""
    dest_bin_dir.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=30.0, follow_redirects=True, headers={"User-Agent": "tuishi-installer/1.0"}) as client:
        r = client.get(f"https://api.github.com/repos/{repo_slug}/releases/latest")
        if r.status_code != 200:
            return None
        assets = r.json().get("assets", [])
        chosen = None
        for a in assets:
            if asset_match.lower() in str(a.get("name", "")).lower():
                chosen = a
                break
        if not chosen:
            return None
        url = str(chosen.get("browser_download_url", ""))
        fname = str(chosen.get("name", "tool.bin"))
        if not url:
            return None
        log_cb(f"Downloading: {url}")
        dl = client.get(url)
        if dl.status_code != 200:
            return None
        target = dest_bin_dir / fname
        target.write_bytes(dl.content)
        if target.suffix.lower() == ".zip":
            with zipfile.ZipFile(target, "r") as zf:
                for member in zf.namelist():
                    if member.lower().endswith((".exe", ".dll")):
                        out_file = dest_bin_dir / Path(member).name
                        with zf.open(member) as src_f, open(out_file, "wb") as dst_f:
                            shutil.copyfileobj(src_f, dst_f)
            target.unlink(missing_ok=True)
        return dest_bin_dir


def install_requirements_for_app(
    result: AppScanResult,
    log_cb: Callable[[str], None],
) -> tuple[int, int]:
    """Download/install missing requirements for one app and wire its PATH automatically."""
    missing = result.missing_requirements
    if not missing:
        return 0, 0

    app_dir = result.app.directory
    deps_bin = app_dir / ".deps" / "bin"
    deps_py = app_dir / ".deps" / "py"
    installed_count = 0
    failed_count = 0

    pip_reqs = [r for r in missing if r.kind == "pip"]
    tool_reqs = [r for r in missing if r.kind == "tool"]

    if pip_reqs:
        deps_py.mkdir(parents=True, exist_ok=True)
        before_py_bytes = dir_size_bytes(deps_py)
        pkg_names = [r.name for r in pip_reqs]
        log_cb(f"[{result.app.name}] pip install -> {', '.join(pkg_names)}")
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--target", str(deps_py), *pkg_names],
                capture_output=True,
                text=True,
                timeout=180,
            )
            if proc.returncode == 0:
                _record_app_dep_path(app_dir, extra_path=(deps_py / "bin") if (deps_py / "bin").is_dir() else None, python_path=deps_py)
                installed_count += len(pip_reqs)
                delta_py = max(0, dir_size_bytes(deps_py) - before_py_bytes)
                per_pkg = delta_py // max(1, len(pip_reqs))
                for pr in pip_reqs:
                    record_installed_requirement(
                        pr.name, "pip", scope="local", app_id=result.app.id,
                        size_bytes=per_pkg or (pr.size_bytes or 0),
                    )
                log_cb(f"[{result.app.name}] ✓ Python packages installed & PYTHONPATH configured.")
            else:
                failed_count += len(pip_reqs)
                log_cb(f"[{result.app.name}] ✗ pip error: {(proc.stderr or proc.stdout).strip()[:200]}")
        except Exception as exc:
            failed_count += len(pip_reqs)
            log_cb(f"[{result.app.name}] ✗ pip failed: {exc}")

    for req in tool_reqs:
        meta = KNOWN_TOOL_DEFS.get(req.name, {})
        ok = False
        installed_scope = "local"
        before_bin_bytes = dir_size_bytes(deps_bin)
        if meta.get("direct_url") and os.name == "nt":
            deps_bin.mkdir(parents=True, exist_ok=True)
            dest = deps_bin / (f"{req.name}.exe" if not req.name.endswith(".exe") else req.name)
            try:
                log_cb(f"[{result.app.name}] Downloading: {meta['direct_url']}")
                with httpx.Client(timeout=30.0, follow_redirects=True) as client:
                    dl = client.get(meta["direct_url"])
                    if dl.status_code == 200:
                        dest.write_bytes(dl.content)
                        _record_app_dep_path(app_dir, extra_path=deps_bin)
                        ok = True
            except Exception as exc:
                log_cb(f"[{result.app.name}] ✗ Download error ({req.name}): {exc}")

        if not ok and meta.get("github_release") and os.name == "nt":
            try:
                out_dir = _download_github_release_exe(
                    meta["github_release"], meta.get("asset_match", ""), deps_bin, log_cb
                )
                if out_dir is not None:
                    _record_app_dep_path(app_dir, extra_path=deps_bin)
                    ok = True
            except Exception as exc:
                log_cb(f"[{result.app.name}] ✗ GitHub download error ({req.name}): {exc}")

        if not ok and req.winget_id and os.name == "nt" and shutil.which("winget"):
            log_cb(f"[{result.app.name}] installing via winget: {req.winget_id}")
            try:
                wp = subprocess.run(
                    [
                        "winget", "install", "--id", req.winget_id,
                        "--silent", "--accept-package-agreements", "--accept-source-agreements",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if wp.returncode == 0:
                    ok = True
                    installed_scope = "system"
            except Exception as exc:
                log_cb(f"[{result.app.name}] ✗ winget error ({req.name}): {exc}")

        if not ok and sys.platform == "darwin" and meta.get("brew") and shutil.which("brew"):
            log_cb(f"[{result.app.name}] brew install {meta['brew']}")
            try:
                bp = subprocess.run(
                    ["brew", "install", meta["brew"]],
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                if bp.returncode == 0:
                    ok = True
                    installed_scope = "system"
            except Exception as exc:
                log_cb(f"[{result.app.name}] ✗ brew error ({req.name}): {exc}")

        if ok:
            installed_count += 1
            if installed_scope == "local":
                sz = max(0, dir_size_bytes(deps_bin) - before_bin_bytes) or (req.size_bytes or 0)
            else:
                sz = req.size_bytes or int(KNOWN_REQ_ESTIMATE_MB.get(req.name.lower(), 25.0) * 1024 * 1024)
            record_installed_requirement(req.name, "tool", scope=installed_scope, app_id=result.app.id, size_bytes=sz)
            log_cb(f"[{result.app.name}] ✓ {req.name} installed & PATH configured.")
        else:
            failed_count += 1
            log_cb(f"[{result.app.name}] ✗ {req.name} could not be auto-installed.")

    refresh_result_status(result)
    return installed_count, failed_count
