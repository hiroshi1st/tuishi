"""Interactive tuishi shell / stdin-stdout test console (localized TR & EN via TUISHI_LANG)."""

from __future__ import annotations

import os
import sys
from datetime import datetime


def main() -> None:
    is_tr = os.environ.get("TUISHI_LANG", "en").lower().startswith("tr")
    print("\033[1;35mtuishi Etkileşimli Test Konsolu\033[0m" if is_tr else "\033[1;35mtuishi Interactive Test Console\033[0m")
    if is_tr:
        print("Komutlar: \033[36mhelp\033[0m, \033[36mtime\033[0m, \033[36menv\033[0m, \033[36mexit\033[0m (veya herhangi bir metin yazın)")
    else:
        print("Commands: \033[36mhelp\033[0m, \033[36mtime\033[0m, \033[36menv\033[0m, \033[36mexit\033[0m (or type any text to echo)")

    while True:
        try:
            sys.stdout.write("\033[32mtuishi-repl>\033[0m ")
            sys.stdout.flush()
            line = sys.stdin.readline()
            if not line:
                print("\nEOF alındı, çıkılıyor." if is_tr else "\nEOF received, exiting.")
                break
            cmd = line.strip()
            if not cmd:
                continue
            low = cmd.lower()
            if low in ("exit", "quit", "q"):
                print("\033[33mGörüşmek üzere!\033[0m" if is_tr else "\033[33mGoodbye!\033[0m")
                break
            if low == "help":
                print("Kullanılabilir komutlar: help, time, env, exit" if is_tr else "Available commands: help, time, env, exit")
            elif low == "time":
                now_str = datetime.now().strftime("%H:%M:%S · %d.%m.%Y")
                print(f"Şu anki saat: {now_str}" if is_tr else f"Current time: {now_str}")
            elif low == "env":
                print(f"XDG_CONFIG_HOME = {os.environ.get('XDG_CONFIG_HOME', '-')}")
                print(f"XDG_STATE_HOME  = {os.environ.get('XDG_STATE_HOME', '-')}")
            else:
                print(f"Yankı: {cmd}" if is_tr else f"Echo: {cmd}")
        except (EOFError, KeyboardInterrupt):
            print("\nKesildi, çıkılıyor." if is_tr else "\nInterrupted, exiting.")
            break


if __name__ == "__main__":
    main()
