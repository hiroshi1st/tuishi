"""Curated GitHub Awesome-TUI catalog parser, OS-filtered Release asset resolver, and downloader."""

from __future__ import annotations

import gzip
import html
import json
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

import httpx

from .app_manager import install_app_from_source
from .config import APPS_DIR, DEFAULT_GITHUB_CURATED_LISTS, ROOT_DIR, detect_os, load_settings
from .discovery import AppEntry, discover_os_apps
from .scanner import AppScanResult, scan_single_app

CURATED_TUI_LISTS: tuple[str, ...] = DEFAULT_GITHUB_CURATED_LISTS

_GITHUB_SLUG_INPUT_RE = re.compile(
    r"^(?:https?://(?:www\.)?github\.com/|github\.com/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/.*|[?#].*)?$",
    re.IGNORECASE,
)


def parse_github_repo_slug(raw: str) -> str | None:
    """Normalize a GitHub URL or 'owner/repo' string into 'owner/repo', or None if invalid."""
    text = (raw or "").strip()
    if not text or " " in text:
        return None
    m = _GITHUB_SLUG_INPUT_RE.match(text)
    if not m:
        return None
    owner, repo = m.group(1), m.group(2)
    if owner.lower() in {"features", "explore", "topics", "orgs", "settings", "marketplace"}:
        return None
    return f"{owner}/{repo}"

_CACHE_DIR = ROOT_DIR / ".tuishi_cache"
_CATALOG_CACHE_PATH = _CACHE_DIR / "github_tuis_cache.json.gz"
_LEGACY_CACHE_PATH = _CACHE_DIR / "github_tuis_cache.json"

# Headings or <summary> blocks representing developer libraries/frameworks rather than runnable TUI apps.
_LIBRARY_SECTION_KEYWORDS: tuple[str, ...] = (
    "libraries",
    "library",
    "frameworks",
    "framework",
    "widgets",
    "widget",
    "bindings",
    "binding",
    "toolkits",
    "toolkit",
    "crates",
    "utilities",
    "ecosystem",
    "table of contents",
    "contents",
    "contributing",
    "use it",
    "resources",
)

_SELF_SLUGS: frozenset[str] = frozenset(
    {
        "handyutils/justtuit",
        "rothgar/awesome-tuis",
        "ratatui/awesome-ratatui",
        "ratatui/ratatui",
        "fdehau/tui-rs",
        "sindresorhus/awesome",
    }
)

_BULLET_REPO_RE = re.compile(
    r"^\s*[-*]\s+\[([^\]]+)\]\((https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+))(?:/[^\)]*)?\)\s*(.*)$"
)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_SUMMARY_RE = re.compile(r"<summary[^>]*>(.*?)</summary>", re.IGNORECASE)
_ASSET_BLOCK_RE = re.compile(
    r"<li[^>]*>(.*?)</li>",
    re.DOTALL | re.IGNORECASE,
)
_ASSET_HREF_RE = re.compile(
    r'href="(/[^/"]+/[^/"]+/releases/download/([^/"]+)/([^"?#]+))"',
    re.IGNORECASE,
)
_SIZE_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:Bytes|KB|MB|GB|KiB|MiB|GiB))\b", re.IGNORECASE)

_IGNORED_ASSET_SUFFIXES: tuple[str, ...] = (
    ".sha256",
    ".sha512",
    ".sha1",
    ".md5",
    ".b2",
    ".asc",
    ".sig",
    ".minisig",
    ".pem",
    ".crt",
    ".pub",
    ".sbom",
    ".jsonl",
    ".txt",
    ".1",
    ".man",
    ".json",
    ".zsync",
)


@dataclass
class ReleaseAsset:
    """Single downloadable prebuilt release file from a GitHub Release."""

    name: str
    url: str
    tag: str
    size_text: str = ""
    os_tags: list[str] = field(default_factory=list)


@dataclass
class GitHubTuiRepo:
    """Discovered TUI app entry from curated Awesome-TUI repositories."""

    name: str
    slug: str
    repo_url: str
    summary: str
    category: str
    sources: list[str] = field(default_factory=list)
    release_tag: str = ""
    assets: list[ReleaseAsset] = field(default_factory=list)
    release_checked: bool = False
    is_new: bool = False
    stars: int | None = None
    watchers: int | None = None
    forks: int | None = None
    language: str = ""
    updated_at: str = ""
    meta_checked: bool = False

    def assets_for_os(self, os_name: str) -> list[ReleaseAsset]:
        norm = os_name.lower().strip()
        return [a for a in self.assets if norm in a.os_tags]


def _strip_markdown(text: str) -> str:
    txt = re.sub(r"!\[[^\]]*\]\([^\)]*\)", "", text)
    txt = re.sub(r"\[([^\]]+)\]\([^\)]*\)", r"\1", txt)
    txt = re.sub(r"<[^>]+>", "", txt)
    txt = txt.lstrip(" -–—:•|").strip()
    txt = re.sub(r"\s+", " ", txt)
    return txt[:180]


def classify_asset_oses(filename: str) -> list[str]:
    """Infer target OS folders compatible with a GitHub release asset filename."""
    low = filename.lower().strip()
    if not low or any(low.endswith(ext) for ext in _IGNORED_ASSET_SUFFIXES):
        return []
    if low.startswith("source-code") or low in {"source.zip", "source.tar.gz"}:
        return []

    matched: list[str] = []

    has_win_tok = bool(
        re.search(r"(windows|win64|win32|msvc|mingw|\bwin\b|[-_.]win[-_.]|\.(?:exe|msi)$)", low)
    )
    has_mac_tok = bool(
        re.search(r"(darwin|macos|apple[-_]darwin|\bosx\b|\bmac\b|\.(?:dmg|pkg)$)", low)
    )
    has_android_tok = bool(re.search(r"(android|termux|\.apk$)", low))
    has_ios_tok = bool(re.search(r"(\bios\b|iphone|ipad|\.ipa$)", low))
    has_linux_tok = bool(
        re.search(r"(linux|musl|gnu|unknown-linux|appimage|\.(?:deb|rpm|appimage)$)", low)
    )
    has_bsd_tok = bool(re.search(r"(freebsd|openbsd|netbsd|dragonfly)", low))

    if has_win_tok and not (has_mac_tok or has_linux_tok or has_android_tok or has_ios_tok or has_bsd_tok):
        matched.append("windows")
    if has_linux_tok and not (has_win_tok or has_mac_tok or has_android_tok or has_ios_tok or has_bsd_tok):
        matched.append("linux")
    if has_mac_tok and not (has_win_tok or has_linux_tok or has_android_tok or has_ios_tok or has_bsd_tok):
        matched.append("macos")
    if has_android_tok:
        matched.append("android")
    if has_ios_tok:
        matched.append("ios")
    return matched


def parse_awesome_readme(markdown_text: str, list_slug: str) -> list[GitHubTuiRepo]:
    """Extract runnable TUI applications from an awesome README while filtering out libraries/frameworks."""
    repos: list[GitHubTuiRepo] = []
    skip_heading_level: int | None = None
    skip_details = False
    cur_category = list_slug.split("/")[-1]

    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()

        # <details><summary>Category</summary> tracking (used by justtuit & awesome-tuis)
        if "</details>" in line.lower():
            skip_details = False
            continue
        sm = _SUMMARY_RE.search(line)
        if sm:
            sec_title = re.sub(r"<[^>]+>", "", sm.group(1)).strip()
            low_sec = sec_title.lower()
            cur_category = sec_title or cur_category
            skip_details = any(kw in low_sec for kw in _LIBRARY_SECTION_KEYWORDS)
            continue

        hm = _HEADING_RE.match(line)
        if hm:
            lvl = len(hm.group(1))
            title = re.sub(r"\[([^\]]+)\]\([^\)]*\)", r"\1", hm.group(2))
            title = re.sub(r"<[^>]+>", "", title).strip()
            low_t = title.lower()
            if skip_heading_level is not None and lvl <= skip_heading_level:
                skip_heading_level = None
            if skip_heading_level is None and any(kw in low_t for kw in _LIBRARY_SECTION_KEYWORDS):
                skip_heading_level = lvl
            else:
                cur_category = title or cur_category
            continue

        if skip_details or skip_heading_level is not None:
            continue

        bm = _BULLET_REPO_RE.match(raw_line)
        if not bm:
            continue
        disp_name = bm.group(1).strip()
        owner = bm.group(3).strip()
        repo = bm.group(4).strip()
        if repo.endswith(".git"):
            repo = repo[:-4]
        slug = f"{owner}/{repo}"
        if slug.lower() in _SELF_SLUGS or slug.lower() == list_slug.lower():
            continue
        # Ignore links that point to GitHub user profiles / gists / docs non-app noise
        if repo.lower() in {"awesome", "awesome-tuis", "awesome-ratatui", "justtuit"}:
            continue

        summary = _strip_markdown(bm.group(5))
        repos.append(
            GitHubTuiRepo(
                name=disp_name or repo,
                slug=slug,
                repo_url=f"https://github.com/{slug}",
                summary=summary,
                category=cur_category,
                sources=[list_slug],
            )
        )
    return repos


def _resolve_active_lists(curated_lists: list[str] | tuple[str, ...] | None) -> list[str]:
    if curated_lists is not None:
        return [s for s in (parse_github_repo_slug(x) for x in curated_lists) if s]
    saved = load_settings().get("github_curated_lists")
    if isinstance(saved, list):
        return [s for s in (parse_github_repo_slug(x) for x in saved) if s]
    return list(CURATED_TUI_LISTS)


def has_saved_github_cache(curated_lists: list[str] | tuple[str, ...] | None = None) -> tuple[bool, float]:
    """Return (has_cached_catalog_and_releases, saved_timestamp) without hitting the network."""
    cache = _load_cache()
    repos = cache.get("repos")
    rels = cache.get("releases")
    if isinstance(repos, list) and len(repos) > 0 and isinstance(rels, dict) and len(rels) > 0:
        if curated_lists is not None:
            wanted = [s.lower() for s in _resolve_active_lists(curated_lists)]
            cached = [str(x).lower() for x in cache.get("curated_lists", list(CURATED_TUI_LISTS))]
            if wanted != cached:
                return False, 0.0
        return True, float(cache.get("catalog_ts", 0))
    return False, 0.0


def fetch_curated_catalog(
    allow_network: bool = True,
    force_refresh: bool = False,
    curated_lists: list[str] | tuple[str, ...] | None = None,
) -> list[GitHubTuiRepo]:
    """Load cached TUI apps immediately when present, or fetch fresh entries across active curated lists."""
    active_lists = _resolve_active_lists(curated_lists)
    cache = _load_cache()
    now = time.time()
    cached_lists = [str(x).lower() for x in cache.get("curated_lists", list(CURATED_TUI_LISTS))]
    if not force_refresh and cache.get("repos") and [x.lower() for x in active_lists] == cached_lists:
        return _repos_from_cache(cache)

    if not allow_network:
        if [x.lower() for x in active_lists] == cached_lists:
            return _repos_from_cache(cache)
        return []

    old_slugs = {str(item.get("slug", "")).lower() for item in cache.get("repos", []) if isinstance(item, dict)}

    merged: dict[str, GitHubTuiRepo] = {}
    if active_lists:
        with httpx.Client(
            timeout=10.0,
            follow_redirects=True,
            headers={"User-Agent": "tuishi-github-browser/1.0"},
        ) as client:
            for list_slug in active_lists:
                for br in ("main", "master"):
                    try:
                        resp = client.get(f"https://raw.githubusercontent.com/{list_slug}/{br}/README.md")
                        if resp.status_code == 200 and resp.text:
                            for item in parse_awesome_readme(resp.text, list_slug):
                                key = item.slug.lower()
                                if key not in merged:
                                    if old_slugs and key not in old_slugs:
                                        item.is_new = True
                                    merged[key] = item
                                else:
                                    existing = merged[key]
                                    if list_slug not in existing.sources:
                                        existing.sources.append(list_slug)
                                    if not existing.summary and item.summary:
                                        existing.summary = item.summary
                            break
                    except Exception:
                        continue

    # Carry over any cached release metadata already known
    rel_cache: dict[str, dict] = cache.get("releases", {})
    for key, repo in merged.items():
        if key in rel_cache:
            rc = rel_cache[key]
            repo.release_tag = str(rc.get("tag", ""))
            repo.release_checked = bool(rc.get("checked", False))
            repo.assets = [
                ReleaseAsset(
                    name=a["name"],
                    url=a["url"],
                    tag=a.get("tag", repo.release_tag),
                    size_text=a.get("size_text", ""),
                    os_tags=list(a.get("os_tags", [])),
                )
                for a in rc.get("assets", [])
            ]
            repo.stars = rc.get("stars")
            repo.watchers = rc.get("watchers")
            repo.forks = rc.get("forks")
            repo.language = str(rc.get("language", ""))
            repo.updated_at = str(rc.get("updated_at", ""))
            repo.meta_checked = bool(rc.get("meta_checked", False))

    out = sorted(merged.values(), key=lambda r: (not r.is_new, r.name.lower()))
    _save_cache(out, rel_cache, now, curated_lists=active_lists)
    return out


def fetch_repo_releases(repo: GitHubTuiRepo, client: httpx.Client) -> GitHubTuiRepo:
    """Resolve latest GitHub Release tag + OS-classified downloadable assets via rate-limit-free web endpoints."""
    owner, rname = repo.slug.split("/", 1)
    latest_url = f"https://github.com/{owner}/{rname}/releases/latest"
    try:
        tag = ""
        r = client.head(latest_url, follow_redirects=False)
        if r.status_code == 429:
            retry_after = float(r.headers.get("retry-after", "2") or 2)
            time.sleep(min(4.0, max(0.8, retry_after)))
            r = client.head(latest_url, follow_redirects=False)
        if r.status_code == 429:
            repo.release_checked = False
            return repo

        if r.status_code in (301, 302, 303, 307, 308):
            loc = r.headers.get("location", "")
            if "/releases/tag/" in loc:
                tag = loc.rstrip("/").split("/releases/tag/")[-1]
        elif r.status_code in (405, 501):
            r = client.get(latest_url, follow_redirects=True)
            final_url = str(r.url).rstrip("/")
            if "/releases/tag/" in final_url:
                tag = final_url.split("/releases/tag/")[-1]
        elif r.status_code == 200:
            # No /releases/latest redirect (either no releases or prerelease-only repo); inspect /releases lightly
            rg = client.get(f"https://github.com/{owner}/{rname}/releases", follow_redirects=True)
            if rg.status_code == 200 and rg.text:
                m = re.search(rf'href="/{re.escape(owner)}/{re.escape(rname)}/releases/tag/([^"?#]+)"', rg.text, re.I)
                if m:
                    tag = m.group(1)

        if not tag:
            repo.release_checked = True
            return repo

        repo.release_tag = html.unescape(tag)
        exp = client.get(
            f"https://github.com/{owner}/{rname}/releases/expanded_assets/{tag}",
            follow_redirects=True,
        )
        if exp.status_code == 429:
            retry_after = float(exp.headers.get("retry-after", "2") or 2)
            time.sleep(min(4.0, max(0.8, retry_after)))
            exp = client.get(
                f"https://github.com/{owner}/{rname}/releases/expanded_assets/{tag}",
                follow_redirects=True,
            )
        if exp.status_code == 429:
            repo.release_checked = False
            return repo
        if exp.status_code != 200 or not exp.text:
            repo.release_checked = True
            return repo

        parsed_assets: list[ReleaseAsset] = []
        seen_urls: set[str] = set()
        for li_m in _ASSET_BLOCK_RE.finditer(exp.text):
            block = li_m.group(1)
            href_m = _ASSET_HREF_RE.search(block)
            if not href_m:
                continue
            rel_href = href_m.group(1)
            fname = html.unescape(href_m.group(3))
            os_tags = classify_asset_oses(fname)
            if not os_tags:
                continue
            full_url = f"https://github.com{rel_href}"
            if full_url in seen_urls:
                continue
            seen_urls.add(full_url)
            sm = _SIZE_RE.search(block)
            size_txt = sm.group(1) if sm else ""
            parsed_assets.append(
                ReleaseAsset(
                    name=fname,
                    url=full_url,
                    tag=repo.release_tag,
                    size_text=size_txt,
                    os_tags=os_tags,
                )
            )
        repo.assets = parsed_assets
        repo.release_checked = True
    except Exception:
        # Leave unchecked on transient timeouts so next run can complete cleanly
        repo.release_checked = False
    return repo


def _meta_cache_dict(res: GitHubTuiRepo) -> dict:
    return {
        "tag": res.release_tag,
        "checked": res.release_checked,
        "assets": [asdict(a) for a in res.assets],
        "stars": res.stars,
        "watchers": res.watchers,
        "forks": res.forks,
        "language": res.language,
        "updated_at": res.updated_at,
        "meta_checked": res.meta_checked,
    }


def _parse_int_str(raw: str | None) -> int | None:
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9]", "", raw)
    return int(cleaned) if cleaned else None


def fetch_repo_metadata(repo: GitHubTuiRepo, client: httpx.Client) -> GitHubTuiRepo:
    """Fetch stars, watching, forks, primary language, and last updated timestamp without REST API rate limits."""
    owner, rname = repo.slug.split("/", 1)
    rate_limited = False
    try:
        hc = client.get(
            f"https://github.com/{owner}/{rname}/hovercard",
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        if hc.status_code == 429:
            time.sleep(min(3.5, max(1.0, float(hc.headers.get("retry-after", "2") or 2))))
            hc = client.get(
                f"https://github.com/{owner}/{rname}/hovercard",
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
        if hc.status_code == 429:
            rate_limited = True
        elif hc.status_code == 200 and hc.text:
            h = hc.text
            lm = re.search(r'itemprop="programmingLanguage"[^>]*>\s*([^<]+?)\s*<', h)
            if lm:
                repo.language = html.unescape(lm.group(1).strip())
            um = re.search(r'<relative-time[^>]*datetime="([^"]+)"', h)
            if um:
                repo.updated_at = um.group(1).strip()
            sm = re.search(r'stargazers"[\s\S]{0,600}?</svg>\s*([\d,]+)', h)
            if sm and repo.stars is None:
                repo.stars = _parse_int_str(sm.group(1))
            fm = re.search(r'forks"[\s\S]{0,600}?</svg>\s*([\d,]+)', h)
            if fm and repo.forks is None:
                repo.forks = _parse_int_str(fm.group(1))

        page = client.get(f"https://github.com/{owner}/{rname}")
        if page.status_code == 429:
            time.sleep(min(3.5, max(1.0, float(page.headers.get("retry-after", "2") or 2))))
            page = client.get(f"https://github.com/{owner}/{rname}")
        if page.status_code == 429:
            rate_limited = True
        elif page.status_code == 200 and page.text:
            pt = page.text
            ms = re.search(r'"stargazerCount"\s*:\s*(\d+)', pt)
            mw = re.search(r'"watcherCount"\s*:\s*(\d+)', pt)
            mf = re.search(r'"forksCount"\s*:\s*(\d+)', pt)
            if ms:
                repo.stars = int(ms.group(1))
            if mw:
                repo.watchers = int(mw.group(1))
            if mf:
                repo.forks = int(mf.group(1))
        repo.meta_checked = not rate_limited
    except Exception:
        repo.meta_checked = False
    return repo


def resolve_releases_streaming(
    repos: list[GitHubTuiRepo],
    on_batch: Callable[[int, int], None] | None = None,
    *,
    force_refresh: bool = False,
    max_workers: int = 6,
    stop_event: threading.Event | None = None,
) -> list[GitHubTuiRepo]:
    """Concurrently check GitHub Releases using a pooled Keep-Alive client and checkpoint cache."""
    pending = [r for r in repos if force_refresh or not r.release_checked]
    total = len(repos)
    done_count = total - len(pending)
    if on_batch:
        on_batch(done_count, total)
    if not pending:
        return repos

    cache = _load_cache()
    rel_cache: dict[str, dict] = cache.get("releases", {})
    cat_ts = float(cache.get("catalog_ts", time.time()))
    timeout = httpx.Timeout(connect=3.5, read=5.0, write=3.5, pool=4.0)
    limits = httpx.Limits(max_connections=max_workers + 2, max_keepalive_connections=max_workers + 2)

    with httpx.Client(
        timeout=timeout,
        limits=limits,
        headers={"User-Agent": "tuishi-github-browser/1.0"},
    ) as shared_client:
        def _job(r: GitHubTuiRepo) -> GitHubTuiRepo:
            if stop_event is not None and stop_event.is_set():
                return r
            return fetch_repo_releases(r, shared_client)

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_job, r) for r in pending]
            for fut in as_completed(futs):
                if stop_event is not None and stop_event.is_set():
                    for pending_fut in futs:
                        pending_fut.cancel()
                    break
                res = fut.result()
                done_count += 1
                if res.release_checked:
                    rel_cache[res.slug.lower()] = _meta_cache_dict(res)
                if on_batch:
                    on_batch(done_count, total)
                if done_count % 25 == 0:
                    _save_cache(repos, rel_cache, cat_ts)

    _save_cache(repos, rel_cache, cat_ts)
    return repos


def enrich_repo_metadata_streaming(
    repos: list[GitHubTuiRepo],
    on_batch: Callable[[int, int], None] | None = None,
    *,
    target_os: str | None = None,
    force_refresh: bool = False,
    max_workers: int = 6,
    stop_event: threading.Event | None = None,
) -> list[GitHubTuiRepo]:
    """Concurrently backfill stars, watching, forks, language, and last-updated into cache."""
    if target_os:
        candidates = [r for r in repos if r.assets_for_os(target_os)]
    else:
        candidates = [r for r in repos if r.assets]
    pending = [r for r in candidates if force_refresh or not r.meta_checked]
    total = len(candidates)
    done_count = total - len(pending)
    if not pending:
        return repos

    cache = _load_cache()
    rel_cache: dict[str, dict] = cache.get("releases", {})
    cat_ts = float(cache.get("catalog_ts", time.time()))
    timeout = httpx.Timeout(connect=3.5, read=6.0, write=3.5, pool=4.0)
    limits = httpx.Limits(max_connections=max_workers + 2, max_keepalive_connections=max_workers + 2)

    with httpx.Client(
        timeout=timeout,
        limits=limits,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0 tuishi-github-browser/1.0"},
    ) as shared_client:
        def _job(r: GitHubTuiRepo) -> GitHubTuiRepo:
            if stop_event is not None and stop_event.is_set():
                return r
            return fetch_repo_metadata(r, shared_client)

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_job, r) for r in pending]
            for fut in as_completed(futs):
                if stop_event is not None and stop_event.is_set():
                    for pending_fut in futs:
                        pending_fut.cancel()
                    break
                res = fut.result()
                done_count += 1
                if res.meta_checked:
                    rel_cache[res.slug.lower()] = _meta_cache_dict(res)
                if on_batch:
                    on_batch(done_count, total)
                if done_count % 10 == 0:
                    _save_cache(repos, rel_cache, cat_ts)

    _save_cache(repos, rel_cache, cat_ts)
    return repos


def download_and_install_release_asset(
    repo: GitHubTuiRepo,
    asset: ReleaseAsset,
    target_os: str,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[bool, AppEntry | None, AppScanResult | None, str]:
    """Download a GitHub Release asset into apps/<target_os>/<repo>/ and inspect its requirements."""
    os_folder = (target_os or detect_os()).strip().lower()
    folder_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", repo.slug.split("/")[-1]).strip("-") or "tui-app"

    try:
        with tempfile.TemporaryDirectory(prefix="tuishi_gh_") as td:
            dl_path = Path(td) / asset.name
            if progress_cb:
                progress_cb(f"GET {asset.url}")
            with httpx.Client(
                timeout=60.0,
                follow_redirects=True,
                headers={"User-Agent": "tuishi-github-browser/1.0"},
            ) as client:
                with client.stream("GET", asset.url) as resp:
                    if resp.status_code >= 400:
                        return False, None, None, f"HTTP {resp.status_code}"
                    with open(dl_path, "wb") as out_fh:
                        for chunk in resp.iter_bytes(65536):
                            out_fh.write(chunk)

            if progress_cb:
                progress_cb(f"Installing {asset.name} -> apps/{os_folder}/{folder_name}")
            ok, dest_dir, info = install_app_from_source(
                dl_path,
                category="external",
                target_os=os_folder,
                custom_name=folder_name,
            )
            if not ok or dest_dir is None:
                return False, None, None, info

        # Locate resulting AppEntry and scan its README + binary for dependencies
        entries = [e for e in discover_os_apps(os_folder) if e.directory == dest_dir]
        entry = entries[0] if entries else AppEntry(
            id=f"ext:{os_folder}:{dest_dir.name}",
            name=repo.name,
            folder_name=dest_dir.name,
            source="external",
            os_name=os_folder,
            directory=dest_dir,
            executable=None,
        )
        # Hint the scanner with the known repo_url via README if archive lacked one
        readme_hint = dest_dir / ".tuishi_source.md"
        if not any((dest_dir / n).exists() for n in ("README.md", "readme.md")):
            try:
                readme_hint.write_text(f"# {repo.name}\n{repo.repo_url}\n{repo.summary}\n", encoding="utf-8")
            except OSError:
                pass

        scan_res = scan_single_app(entry, allow_network=True)
        return True, entry, scan_res, str(dest_dir)
    except Exception as exc:
        return False, None, None, str(exc)


def _load_cache() -> dict:
    if _CATALOG_CACHE_PATH.is_file():
        try:
            with gzip.open(_CATALOG_CACHE_PATH, "rt", encoding="utf-8") as fh:
                raw = json.load(fh)
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}
    if _LEGACY_CACHE_PATH.is_file():
        try:
            raw = json.loads(_LEGACY_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                # Migrate legacy uncompressed cache to compact gzip automatically
                _CACHE_DIR.mkdir(parents=True, exist_ok=True)
                with gzip.open(_CATALOG_CACHE_PATH, "wt", encoding="utf-8") as gz:
                    json.dump(raw, gz, ensure_ascii=False, separators=(",", ":"))
                _LEGACY_CACHE_PATH.unlink(missing_ok=True)
                return raw
        except Exception:
            pass
    return {}


def _repos_from_cache(cache: dict) -> list[GitHubTuiRepo]:
    rel_cache: dict[str, dict] = cache.get("releases", {})
    out: list[GitHubTuiRepo] = []
    for item in cache.get("repos", []):
        slug = str(item.get("slug", ""))
        rc = rel_cache.get(slug.lower(), {})
        assets = [
            ReleaseAsset(
                name=a["name"],
                url=a["url"],
                tag=a.get("tag", rc.get("tag", "")),
                size_text=a.get("size_text", ""),
                os_tags=list(a.get("os_tags", [])),
            )
            for a in rc.get("assets", [])
        ]
        out.append(
            GitHubTuiRepo(
                name=item["name"],
                slug=slug,
                repo_url=item["repo_url"],
                summary=item.get("summary", ""),
                category=item.get("category", ""),
                sources=list(item.get("sources", [])),
                release_tag=str(rc.get("tag", "")),
                assets=assets,
                release_checked=bool(rc.get("checked", False)),
                is_new=bool(item.get("is_new", False)),
                stars=rc.get("stars"),
                watchers=rc.get("watchers"),
                forks=rc.get("forks"),
                language=str(rc.get("language", "")),
                updated_at=str(rc.get("updated_at", "")),
                meta_checked=bool(rc.get("meta_checked", False)),
            )
        )
    return out


def _save_cache(
    repos: list[GitHubTuiRepo],
    rel_cache: dict[str, dict],
    catalog_ts: float,
    *,
    curated_lists: list[str] | None = None,
) -> None:
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        existing_lists = curated_lists
        if existing_lists is None:
            existing_lists = list(_load_cache().get("curated_lists", list(CURATED_TUI_LISTS)))
        payload = {
            "catalog_ts": catalog_ts,
            "curated_lists": existing_lists,
            "repos": [
                {
                    "name": r.name,
                    "slug": r.slug,
                    "repo_url": r.repo_url,
                    "summary": r.summary,
                    "category": r.category,
                    "sources": r.sources,
                    "is_new": r.is_new,
                }
                for r in repos
            ],
            "releases": rel_cache,
        }
        tmp = _CATALOG_CACHE_PATH.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        tmp.replace(_CATALOG_CACHE_PATH)
        if _LEGACY_CACHE_PATH.exists():
            _LEGACY_CACHE_PATH.unlink(missing_ok=True)
    except OSError:
        pass
