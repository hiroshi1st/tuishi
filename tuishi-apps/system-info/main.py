"""System telemetry and tuishi environment inspector (localized TR & EN via TUISHI_LANG)."""

from __future__ import annotations

import os
import platform
import sys
from datetime import datetime


def main() -> None:
    is_tr = os.environ.get("TUISHI_LANG", "en").lower().startswith("tr")
    print(
        "\033[1;36m=== tuishi Sistem & Ortam Denetçisi ===\033[0m"
        if is_tr
        else "\033[1;36m=== tuishi System & Environment Inspector ===\033[0m"
    )
    print(f"{'Tarih / Saat' if is_tr else 'Date / Time '} : {datetime.now().strftime('%d.%m.%Y %H:%M:%S')}")
    print(f"{'İşletim Sist.' if is_tr else 'OS Platform '} : {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"{'Python       ' if is_tr else 'Python      '} : {sys.version.split()[0]} ({sys.executable})")
    print(f"{'Çalışma Diz. ' if is_tr else 'Working Dir '} : {os.getcwd()}")

    try:
        import psutil  # type: ignore

        mem = psutil.virtual_memory()
        cpu_pct = psutil.cpu_percent(interval=0.2)
        if is_tr:
            print(
                f"CPU / Bellek : %{cpu_pct:.1f} CPU  |  "
                f"{mem.used / (1024**3):.1f} / {mem.total / (1024**3):.1f} GB RAM (%{mem.percent:.0f})"
            )
        else:
            print(
                f"CPU / Memory : {cpu_pct:.1f}% CPU  |  "
                f"{mem.used / (1024**3):.1f} / {mem.total / (1024**3):.1f} GB RAM ({mem.percent:.0f}%)"
            )
    except ImportError:
        pass

    print(
        "\n\033[1;33m[Otomatik Enjekte Edilen Ortam Değişkenleri]\033[0m"
        if is_tr
        else "\n\033[1;33m[Auto-Injected Environment Variables]\033[0m"
    )
    unset = "(tanımsız)" if is_tr else "(unset)"
    print(f"XDG_CONFIG_HOME : {os.environ.get('XDG_CONFIG_HOME', unset)}")
    print(f"XDG_STATE_HOME  : {os.environ.get('XDG_STATE_HOME', unset)}")
    print(f"XDG_DATA_HOME   : {os.environ.get('XDG_DATA_HOME', unset)}")
    path_lbl = "PATH (ilk 3)" if is_tr else "PATH (top 3)"
    print(f"{path_lbl:<16}: {os.pathsep.join(os.environ.get('PATH', '').split(os.pathsep)[:3])}")
    print("\033[32m✓ Kontroller tamamlandı.\033[0m" if is_tr else "\033[32m✓ Checks completed.\033[0m")


if __name__ == "__main__":
    main()
