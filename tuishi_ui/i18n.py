"""Pure Turkish (tr) and English (en) localization strings for tuishi."""

from __future__ import annotations

TRANSLATIONS: dict[str, dict[str, str]] = {
    "tr": {
        "tab_home": "ana menü",
        "tab_terminal": "terminal",
        "tab_scan": "tarama",
        "tab_manage": "uygulama yönetimi",
        "tab_github": "github tui apps",
        "tab_settings": "ayarlar",
        "tab_logs": "kayıtlar",
        "tab_help": "yardım",
        "col_general": "Tuishi Genel",
        "col_tuishi_apps": "Tuishi Uygulamaları",
        "col_external_apps": "Harici Uygulamalar",
        "btn_terminal": "terminal",
        "btn_scan": "tarama",
        "btn_manage": "uygulama yükle / sil",
        "btn_github": "github tui apps",
        "btn_settings": "ayarlar",
        "btn_logs": "kayıtlar",
        "btn_help": "yardım",
        "system_prefix": "sistem",
        "empty_results": "  (sonuç yok)",
        "status_ready": "○ hazır",
        "status_running": "[bold green]● çalışıyor[/bold green]",
        "status_stopped": "○ durdu",
        "sess_start": "başlat",
        "sess_fullscreen": "tam ekran",
        "sess_native": "yerel konsol",
        "sess_exit_fullscreen": "tam ekrandan çık",
        "sess_stop": "durdur",
        "sess_raw_off": "ham tuş: kapalı",
        "sess_raw_on": "ham tuş: açık",
        "sess_clear": "temizle",
        "sess_close": "kapat",
        "sess_input_ph": "girdi gönder (enter)…",
        "toast_fullscreen_on": "Tam ekran modu — çıkmak için F6 veya F11'e basın",
        "key_enter": "enter",
        "logs_title": "sistem ve süreç kayıtları",
        "btn_clear": "temizle",
        "help_title_1": "nasıl kullanılır? (how to use — genel akış)",
        "help_body_1": (
            "• sekmeler (chrome tarzı): üstteki '+' ile yeni ana menü sekmesi açabilir, '×' ile sekmeleri kapatabilir "
            "ve aynı anda birden fazla TUI veya terminal sekmesini çalıştırabilirsiniz. Sekme sayısı arttıkça başlıklar otomatik uyum sağlar.\n"
            "• yön tuşları & odak: ana menüde ←/→ ile sütunlar arası, ↑/↓ ile öğeler arası gezinin. En üstte ↑ basarak "
            "üst sekme çubuğuna çıkabilir, ←/→ ile sekme seçip ↓ ile içeriğe dönebilirsiniz. Pencerelerde (modal) ←/→/↑/↓, Enter ve Esc çalışır.\n"
            "• ekran modları: F6 sekme ve alt çubuğu gizleyip uygulamayı tuishi içinde tam ekran yapar. "
            "Ctrl+F6 (yerel konsol) Sixel/Kitty piksel görseller için uygulamayı doğrudan dış terminalde açıp çıkışta tuishi'ye döner. "
            "F4 (ham tuş modu) tüm yön/özel tuşları doğrudan arka plandaki uygulamaya aktarır.\n"
            "• ortam izolasyonu: harici uygulamalar başlatılırken PATH, XDG_CONFIG_HOME, XDG_STATE_HOME, APPDATA ve "
            "LOCALAPPDATA otomatik olarak uygulamanın kendi klasörüne yönlendirilir."
        ),
        "help_title_2": "ana menü butonları ve sekmelerin işlevleri",
        "help_body_2": (
            "1) Tuishi Genel Sütunu:\n"
            "• terminal: bilgisayardaki tüm uyumlu kabukları tespit eder (Windows: pwsh, powershell, cmd, git-bash, wsl, nu; "
            "Linux/macOS: /etc/shells ve PATH üzerinden bash, zsh, fish vb.) ve seçim penceresiyle kullanıcı ev dizininde açar.\n"
            "• tarama (scan): tuishi-apps/ ve apps/<os>/ içindeki uygulamaları tarar; resmi repo/site, özet, eksik gereksinimler ve "
            "tahmini indirme boyutlarını listeler. Tek tek veya 'tümünü toplu indir' ile indirip PATH/PYTHONPATH'ı otomatik bağlar.\n"
            "• github tui uygulamaları: toplu TUI depolarını (justtuit, awesome-tuis, awesome-ratatui + özel eklenenler) tarar; "
            "yıldız (★), izleyici (👁), çatal (⑂), dil ve son güncelleme bilgisini gösterir. Seçilen OS için release dosyalarını "
            "indirir ve ardından eksik gereksinimleri boyutlarıyla kurmayı sorar. İlk taramadan sonra önbellekten (.json.gz) anında açılır; "
            "'toplu repo ekle / çıkar' butonuyla yeni GitHub toplu repoları ekleyebilir veya çıkarabilirsiniz.\n"
            "• uygulama yükle / sil: klasör, .zip, .rar, .tar.gz veya tek binary dosyasını tuishi-apps/ veya apps/<os>/ altına kurar "
            "(sonrasında isteğe bağlı tarama sorar) ya da yüklü uygulamaları kalıcı olarak siler.\n"
            "• ayarlar: dil, tema, yazı tipi, logo animasyonu, başlatma modu, OS tespiti, kısayollar, sıfırlama ve disk kullanımı.\n"
            "• kayıtlar: tüm sistem ve alt süreç günlüklerini canlı olarak gösterir.\n"
            "• yardım: kapsamlı kullanım kılavuzu, kısayollar ve kütüphane listesi.\n\n"
            "2) Tuishi Uygulamaları (tuishi-apps/): ai-agent (yapay zeka ajanı), echo-repl ve system-info.\n"
            "3) Harici Uygulamalar (apps/<os>/): aktif işletim sistemi klasöründen dinamik olarak okunan taşınabilir TUI araçları."
        ),
        "help_title_3": "ayarlar ekranındaki bölümler",
        "help_body_3": (
            "• arayüz dili: Türkçe ve İngilizce arasında anında geçiş yapar.\n"
            "• renk paleti (tema): Tuishi Zen, Nordic Frost, Tokyo Night, Gruvbox Warm, Rosé Pine, Matrix Phosphor, "
            "Tuishi Private, Kasane Teto, Hatsune Miku ve yüksek kontrastlı temalar arasından anında renk seçimi.\n"
            "• yazı tipi / metin stili: arama kutusu ve canlı önizleme ile tipografi vurgusunu anında değiştirir.\n"
            "• ana menü logo / animasyonu: Sabit TUISHI, Hareketli Dalga TUISHI, Kasane Teto veya Hatsune Miku banner seçimi.\n"
            "• başlatma davranışı: uygulamaların varsayılan olarak Gömülü Terminal veya Tam Ekran açılması ve Karşılama Ekranı tercihi.\n"
            "• işletim sistemi tespiti: Otomatik Algıla veya manuel hedef OS (windows/linux/macos/android/ios) seçimi ve 'yeniden tespit et'.\n"
            "• klavye kısayolları: tüm platform kısayollarını tek tuşa basarak özelleştirme veya varsayılanlara döndürme.\n"
            "• uygulama yapılandırmaları (fabrika sıfırlama): apps/ altındaki .config, .state, .data, .cache ve çalışma zamanı config.json "
            "dosyalarını silip ilk varsayılanları geri yükler. (Not: Concord gibi sistem Anahtarlık / Windows Credential Manager kullanan "
            "uygulamaların giriş belirteci işletim sistemi kasasında saklanır; çıkış için uygulama içi /logout veya Credential Manager kullanılmalıdır.)\n"
            "• depolama ve disk kullanımı (salt okunur): Tuishi çekirdeği, tuishi-apps, harici uygulamalar, gereksinimler ve yedeklerin "
            "toplam disk kullanımını oranlı çubuk ve en büyük uygulamalarla gösterir."
        ),
        "help_title_4": "klavye kısayolları",
        "help_body_4": (
            "• ctrl+q : Uygulamadan çıkış\n"
            "• ctrl+t : Yeni ana menü sekmesi aç   |   ctrl+w : Aktif sekmeyi kapat\n"
            "• alt+← / alt+→ : Önceki / sonraki sekmeye geç (Ayarlar'dan özelleştirilebilir)\n"
            "• f2 : Ayarlar sekmesini aç   |   f3 : Süreci başlat / durdur\n"
            "• f4 : Ham tuş modunu aç/kapat   |   f5 : Uygulama listesini yenile\n"
            "• f6 / f11 : Uygulama içi tam ekranı aç/kapat   |   ctrl+f6 : Yerel dış konsolda aç\n"
            "• ← / → / ↑ / ↓ : Menü sütunları, öğeler, kartlar ve pencerelerde gezinme\n"
            "• Tab / Shift+Tab / Enter / Esc : Açık uygulama (ai-agent vb.) veya pencerelerde odak/onay/iptal\n"
            "Kısayolların tümünü Ayarlar -> Klavye Kısayolları bölümünden değiştirebilirsiniz."
        ),
        "help_title_5": "gereksinimler (işletim sistemine göre ayrılmış)",
        "help_body_5": (
            "Her işletim sistemi için ayrı gereksinim dosyası hazırlanmıştır (otomatik yüklenmez, yalnızca kendi OS dosyanızı kurun):\n\n"
            "1) Windows — windows-requirements.txt\n"
            "  • Python 3.11+, Windows 10/11 (dahili ConPTY PseudoConsole; Windows Terminal önerilir)\n"
            "  • Python paketleri: textual>=0.50, rich>=13.0, wcwidth>=0.2, httpx>=0.24, rarfile>=4.1, "
            "psutil>=5.9, openai>=1.0, ddgs>=6.0, trafilatura>=1.6\n"
            "  • Opsiyonel araçlar: winget (Tarama sekmesinde otomatik kurulum), UnRAR / 7-Zip (.rar açma için)\n"
            "  • Hızlı başlatıcı: tuishi.bat (kurulum yapmaz, sadece tuishi'yi başlatır)\n"
            "  • Kurulum: pip install -r windows-requirements.txt\n\n"
            "2) Linux — linux-requirements.txt\n"
            "  • Python 3.11+ (dahili POSIX pty, termios, fcntl; ek Win32 paketi gerekmez)\n"
            "  • Sistem paketleri (dağıtıma göre): python3-pip, python3-venv, tar, unrar; /etc/shells kabukları (bash/zsh/fish)\n"
            "  • Kurulum: pip install -r linux-requirements.txt\n\n"
            "3) macOS — macos-requirements.txt\n"
            "  • Python 3.11+ (dahili POSIX pty, termios, fcntl) + opsiyonel Homebrew (brew install unar)\n"
            "  • Kurulum: pip install -r macos-requirements.txt\n\n"
            "• Ortak çapraz platform listesi: requirements.txt"
        ),
        "settings_title": "ayarlar",
        "settings_sec_appearance": "görünüm, dil ve yazı tipi stili",
        "settings_lbl_lang": "arayüz dili (anında uygulanır)",
        "lang_opt_tr": "Türkçe",
        "lang_opt_en": "İngilizce",
        "lang_pill_tr": "türkçe",
        "lang_pill_en": "ingilizce",
        "settings_lbl_theme": "renk paleti (anında uygulanır)",
        "settings_lbl_style": "yazı tipi / metin stili (anında uygulanır)",
        "settings_lbl_logo": "ana menü logo / animasyon (anında uygulanır)",
        "logo_opt_tuishi": "TUISHI (Varsayılan ASCII Logo)",
        "logo_opt_tuishi-anim": "TUISHI (Hareketli Işık Dalgası)",
        "logo_opt_teto": "Kasane Teto (Kayan Metin Animasyonu)",
        "logo_opt_miku": "Hatsune Miku (Kayan Metin Animasyonu)",
        "style_search_ph": "yazı tipi stili ara…",
        "style_no_results": "Eşleşen yazı tipi stili bulunamadı.",
        "settings_preview": (
            "[bold]Önizleme Başlığı[/bold]\n"
            "Normal metin akışı\n"
            "[italic]İtalik vurgu[/italic]\n"
            "[dim]İkincil bilgi[/dim]\n"
            "$ tuishi --durum hazır"
        ),
        "settings_sec_keys": "klavye kısayolları (değiştirmek için seçip Enter'a basın)",
        "btn_reset_keys": "kısayolları varsayılana döndür",
        "modal_key_title": "yeni klavye kısayolu ata",
        "modal_key_body": "'{action}' için yeni tuş kombinasyonuna basın (İptal: Esc).",
        "scan_title": "uygulama ve gereksinim tarayıcı",
        "scan_btn_rescan": "tara",
        "scan_btn_bulk": "tümünü toplu indir",
        "scan_btn_fs": "tam ekran",
        "scan_btn_fs_exit": "tam ekrandan çık",
        "scan_scanning": "uygulamalar, resmi siteler ve gereksinimler taranıyor…",
        "scan_installing": "seçilen gereksinimler indiriliyor ve PATH ayarlanıyor…",
        "scan_summary_hdr": "{total} uygulama  |  ✓ hazır: {ready}  |  ⚠ eksik: {missing}  |  — bilgi yok: {not_found}",
        "scan_ready_apps": "✓ hazır",
        "scan_missing_apps": "⚠ eksik",
        "scan_not_found": "Sonuç bulunamadı",
        "scan_btn_download": "gereksinimleri indir",
        "scan_all_installed": "✓ tüm gereksinimler yüklü",
        "scan_no_reqs": "ek gereksinim tespit edilmedi",
        "scan_none_label": "(yok)",
        "mgr_title": "uygulama yükle / sil",
        "mgr_sec_install": "yeni uygulama yükle",
        "mgr_lbl_cat": "hedef kategori",
        "mgr_cat_tuishi": "Tuishi Uygulamaları (tuishi-apps/)",
        "mgr_cat_external": "Harici Uygulamalar (apps/<işletim-sistemi>/)",
        "mgr_lbl_os": "hedef işletim sistemi",
        "mgr_lbl_path": "kaynak dosya / klasör yolu (klasör, .zip, .rar, .tar.gz, çalıştırılabilir dosya)",
        "mgr_path_ph": "örn: C:\\Downloads\\uygulama.zip  veya  /home/user/app.tar.gz",
        "mgr_lbl_name": "klasör adı (isteğe bağlı — boş bırakılırsa otomatik adlandırılır)",
        "mgr_name_ph": "isteğe bağlı klasör adı…",
        "mgr_btn_install": "uygulamayı yükle",
        "mgr_inst_ok": "✓ '{name}' başarıyla kuruldu: {path}",
        "mgr_inst_err": "✗ Kurulum hatası: {err}",
        "mgr_sec_remove": "yüklü uygulamaları sil",
        "mgr_btn_remove": "sil",
        "mgr_rem_ok": "✓ '{name}' kaldırıldı.",
        "mgr_rem_err": "✗ Silme hatası: {err}",
        "modal_scan_title": "uygulama taraması yapılsın mı?",
        "modal_scan_body": "'{name}' başarıyla eklendi! Nereden geldiğini ve eksik gereksinimleri olup olmadığını kontrol etmek için tarama yapmak ister misiniz?",
        "modal_scan_yes": "evet, taramayı başlat",
        "modal_scan_no": "hayır, sonra",
        "modal_rem_title": "uygulamayı kalıcı olarak sil",
        "modal_rem_body": "'{name}' ({path}) kalıcı olarak silinecektir. Emin misiniz?",
        "modal_rem_yes": "evet, sil",
        "gh_title": "github tui uygulamaları",
        "gh_btn_refresh": "tara / yenile",
        "gh_btn_lists": "toplu repo ekle / çıkar",
        "gh_search_ph": "uygulama veya repo ara…",
        "gh_loading_index": "kayıtlı toplu TUI depoları taranıyor…",
        "gh_loading_rel": "{os} için release dosyaları taranıyor… ({done}/{total} · {matched} uyumlu)",
        "gh_summary_done": "{os} için {total} TUI içinden {matched} release uyumlu uygulama listelendi",
        "gh_summary_cached": "✓ {os} için {matched} uygulama kayıtlı taramadan yüklendi ({ts} · güncellemek için 'tara / yenile')",
        "gh_new_badge": "[YENİ] ",
        "gh_btn_download": "indir ({count})",
        "gh_no_matches": "Seçilen işletim sistemi veya arama için release dosyası bulunan uygulama bulunamadı.",
        "gh_rel_modal_title": "{name} — Releases ({tag})",
        "gh_rel_modal_body": "İndirmek istediğiniz asset dosyasını seçin (hedef: apps/{os}/):",
        "gh_rel_dl_btn": "indir ve kur",
        "gh_lists_title": "toplu github tui depoları",
        "gh_lists_hint": "Kaynakların tutulduğu ayar: tuishi_settings.json -> github_curated_lists",
        "gh_lists_ph": "https://github.com/sahip/repo veya sahip/repo…",
        "gh_lists_add": "ekle",
        "gh_lists_remove": "çıkar",
        "gh_lists_defaults": "varsayılanlara dön",
        "gh_lists_save": "kaydet ve tara",
        "gh_lists_invalid": "Geçersiz GitHub repo adresi (ör: sahibi/depo veya https://github.com/sahibi/depo).",
        "gh_lists_dup": "Bu depo zaten listede mevcut.",
        "gh_lists_empty": "Listede hiç toplu repo kalmadı. En az bir repo ekleyin veya varsayılanlara dönün.",
        "gh_req_modal_title": "{name} — gereksinim kontrolü",
        "gh_req_modal_body": "'{name}' deposunun aşağıdaki gereksinimleri tespit edildi. Eksik olanları indirmek ister misiniz?",
        "gh_req_already": "zaten yüklü",
        "gh_req_missing": "yüklü değil",
        "gh_req_missing_total": "Eksik gereksinim tahmini boyutu: {size}",
        "gh_req_installed_total": "Yüklü gereksinim alanı: {size}",
        "gh_req_btn_install": "gereksinimleri indir",
        "gh_req_btn_skip": "atla (uygulama kurulu)",
        "gh_req_btn_done": "tamam",
        "gh_stat_updated": "Güncellendi: {when}",
        "gh_stat_just_now": "az önce",
        "gh_stat_mins_ago": "{n} dk önce",
        "gh_stat_hours_ago": "{n} sa önce",
        "gh_stat_days_ago": "{n} gün önce",
        "settings_sec_os": "işletim sistemi tespiti",
        "settings_lbl_os": "aktif platform (otomatik algılama veya manuel seçim)",
        "os_opt_auto": "Otomatik Algıla (Tespit Edilen: {host})",
        "os_btn_redetect": "işletim sistemini yeniden tespit et",
        "os_redetect_status": "✓ Tespit edilen sistem: {host} (aktif hedef: apps/{active}/)",
        "term_pick_title": "terminal / kabuk seçimi",
        "term_pick_body": "Sisteminizde {count} kullanılabilir terminal tespit edildi. Hangisini açmak istersiniz?",
        "scan_est_missing": "tahmini gereksinim boyutu: {size}",
        "settings_sec_disk": "depolama ve disk kullanımı",
        "settings_hint_disk": "Salt okunur bilgi — Tuishi, indirilen uygulamalar ve gereksinimlerin bilgisayarınızda kapladığı toplam alan.",
        "disk_loading": "disk kullanımı hesaplanıyor…",
        "disk_core": "Tuishi çekirdek + önbellek",
        "disk_tuishi_apps": "Tuishi uygulamaları (tuishi-apps)",
        "disk_external_apps": "Harici uygulamalar (apps)",
        "disk_reqs": "Gereksinimler (indirilen / bağlı)",
        "disk_backups": "Fabrika yedekleri (.tuishi_factory_defaults)",
        "disk_total": "Toplam Disk Kullanımı",
        "disk_top_apps": "En büyük uygulamalar",
        "disk_apps_unit": "uygulama",
        "disk_reqs_unit": "paket/araç",
        "gh_dl_start": "indiriliyor: {asset} -> apps/{os}/…",
        "gh_dl_done": "✓ '{name}' başarıyla kuruldu: {path}",
        "gh_dl_err": "✗ İndirme/kurulum hatası: {err}",
        "settings_sec_launch": "başlatma davranışı",
        "settings_lbl_launch_mode": "varsayılan uygulama başlatma modu",
        "launch_opt_embedded": "Gömülü Terminal (ConPTY / Çıktı Akışı)",
        "launch_opt_fullscreen": "Tam Ekran (Uygulama İçi)",
        "settings_welcome_on": "açılışta karşılama ekranını göster: açık",
        "settings_welcome_off": "açılışta karşılama ekranını göster: kapalı",
        "settings_sec_configs": "uygulama yapılandırmaları",
        "settings_hint_configs": (
            "apps/ altındaki tüm harici uygulamaların .config / .state / çalışma zamanı ayar dosyalarını temizler "
            "ve orijinal varsayılanları geri yükler."
        ),
        "btn_reset_tuishi_defaults": "varsayılan tuishi ayarlarına dön (EN · Özel · Hareketli)",
        "defaults_restored_fmt": "✓ Varsayılan tuishi ayarları geri yüklendi (İngilizce · Tuishi Private · Hareketli Logo).",
        "btn_reset_configs": "ayarları sıfırla (fabrika ayarları)",
        "modal_reset_title": "fabrika ayarlarına sıfırla",
        "modal_reset_body": (
            "apps/ klasöründeki tüm uygulamaların çalışma zamanı ayarları (.config, .state, "
            "config.json) silinecek ve orijinal varsayılan ayar dosyaları geri "
            "yüklenecektir. Devam edilsin mi?"
        ),
        "modal_cancel": "iptal",
        "modal_confirm": "evet, sıfırla",
        "reset_done_fmt": "✓ sıfırlandı: {apps} uygulama, {dirs} klasör temizlendi, {files} dosya geri yüklendi.",
        "msg_no_exe": "'{name}' için çalıştırılabilir dosya bulunamadı.",
        "msg_starting": "başlatılıyor: {cmd}",
        "msg_started": "süreç aktif → {text}",
        "msg_exited": "süreç sonlandı (çıkış kodu: {code}).",
        "msg_stopping": "süreç durduruluyor...",
        "msg_raw_on": "ham tuş modu açık (çıkmak için F4).",
        "msg_no_proc": "aktif süreç yok; önce 'başlat (gömülü)' butonuna basın.",
        "msg_fs_start": "yerel konsolda başlatılıyor: {name}",
        "msg_fs_err": "yerel konsol hatası: {err}",
        "msg_fs_done": "yerel konsol sonlandı (kod: {code}).",
        "bind_new_tab": "Yeni",
        "bind_close_tab": "Kapat",
        "bind_prev_tab": "Önceki Sekme",
        "bind_next_tab": "Sonraki Sekme",
        "bind_search": "Ara",
        "bind_settings": "Ayar",
        "bind_toggle_proc": "Başlat/Dur",
        "bind_raw": "Ham",
        "bind_refresh": "Yenile",
        "bind_fullscreen": "T.Ekran",
        "bind_native": "Konsol",
        "bind_quit": "Çıkış",
    },
    "en": {
        "tab_home": "home",
        "tab_terminal": "terminal",
        "tab_scan": "scan",
        "tab_manage": "install / remove",
        "tab_github": "github tui apps",
        "tab_settings": "settings",
        "tab_logs": "logs",
        "tab_help": "help",
        "col_general": "Tuishi General",
        "col_tuishi_apps": "Tuishi Apps",
        "col_external_apps": "External Apps",
        "btn_terminal": "terminal",
        "btn_scan": "scan",
        "btn_manage": "install / remove apps",
        "btn_github": "github tui apps",
        "btn_settings": "settings",
        "btn_logs": "logs",
        "btn_help": "help",
        "system_prefix": "system",
        "empty_results": "  (no results)",
        "status_ready": "○ ready",
        "status_running": "[bold green]● running[/bold green]",
        "status_stopped": "○ stopped",
        "sess_start": "start",
        "sess_fullscreen": "fullscreen",
        "sess_native": "native console",
        "sess_exit_fullscreen": "exit fullscreen",
        "sess_stop": "stop",
        "sess_raw_off": "raw keys: off",
        "sess_raw_on": "raw keys: on",
        "sess_clear": "clear",
        "sess_close": "close",
        "sess_input_ph": "send input (enter)…",
        "toast_fullscreen_on": "Fullscreen mode — press F6 or F11 to exit",
        "key_enter": "enter",
        "logs_title": "system and process logs",
        "btn_clear": "clear",
        "help_title_1": "how to use (getting started & navigation)",
        "help_body_1": (
            "• chrome-style tabs: click '+' at the top to open a new home tab, click '×' to close any tab, and run multiple "
            "TUI apps or terminal shells side by side. Tabs shrink and scroll cleanly when many tabs are open.\n"
            "• arrow keys & focus: on Home, use ←/→ across columns and ↑/↓ across items. Press ↑ at the top to jump into "
            "the tab bar, pick tabs with ←/→, and press ↓ to return. Modals support ←/→/↑/↓, Enter, and Esc.\n"
            "• screen modes: F6 toggles in-app fullscreen (hiding top/bottom chrome). Ctrl+F6 (native console) hands control "
            "directly to your outer terminal for Sixel/Kitty graphics and returns cleanly on exit. F4 toggles raw key passthrough.\n"
            "• per-app isolation: external apps automatically receive isolated PATH, XDG_CONFIG_HOME, XDG_STATE_HOME, "
            "APPDATA, and LOCALAPPDATA pointing inside their own app folder."
        ),
        "help_title_2": "home menu buttons & tab modules",
        "help_body_2": (
            "1) Tuishi General Column:\n"
            "• terminal: detects installed shells on your machine (Windows: pwsh, powershell, cmd, git-bash, wsl, nu; "
            "Linux/macOS: /etc/shells & PATH for bash, zsh, fish, etc.) and opens your choice in your user home folder.\n"
            "• scan: inspects every app under tuishi-apps/ and apps/<os>/, discovers official repo/website/summary and missing "
            "requirements with estimated download sizes, and installs them singly or in bulk with automatic PATH/PYTHONPATH wiring.\n"
            "• github tui apps: scans configured curated TUI repositories (justtuit, awesome-tuis, awesome-ratatui + your custom "
            "repos), displays stars (★), watching (👁), forks (⑂), language, and last updated date, downloads OS-matching Release "
            "assets, and offers to install missing dependencies with sizes. Reopens instantly from compressed cache (.json.gz); "
            "use 'add / remove repo lists' to customize curated repository sources.\n"
            "• install / remove apps: install folders, .zip, .rar, .tar.gz, or binaries into tuishi-apps/ or apps/<os>/ (with "
            "optional post-install Scan prompt) or permanently delete installed apps.\n"
            "• settings: configure language, theme, text style, banner animation, launch mode, OS detection, shortcuts, reset, and disk usage.\n"
            "• logs: live platform and subprocess log viewer (RichLog) with clear action.\n"
            "• help: this complete reference guide and library inventory.\n\n"
            "2) Tuishi Apps (tuishi-apps/): ai-agent, echo-repl, system-info, and your custom Python/Textual tools.\n"
            "3) External Apps (apps/<os>/): dynamically scanned portable/external TUI apps for the active OS folder."
        ),
        "help_title_3": "settings sections explained",
        "help_body_3": (
            "• interface language: instant Turkish / English toggle across the entire UI.\n"
            "• color palette (theme): instant themes including Tuishi Zen, Nordic Frost, Tokyo Night, Gruvbox Warm, Rosé Pine, "
            "Matrix Phosphor, Tuishi Private, Kasane Teto, Hatsune Miku, and high-contrast variants.\n"
            "• font / text style: live searchable typography presets with an interactive preview card.\n"
            "• home menu logo / animation: choose Static TUISHI, Animated Wave TUISHI, Kasane Teto, or Hatsune Miku banners.\n"
            "• launch behavior: default embedded vs fullscreen launch mode and startup Welcome Screen toggle.\n"
            "• operating system detection: Auto-Detect or manual OS target (windows/linux/macos/android/ios) + 're-detect OS'.\n"
            "• keyboard shortcuts: rebind any platform shortcut with one keypress or restore defaults.\n"
            "• app configurations (factory reset): deletes runtime .config, .state, .data, .cache, and runtime config.json under "
            "apps/ and restores initial snapshots. (Note: apps using the OS Keychain / Windows Credential Manager, such as Concord's "
            "token in 'auto' mode, persist credentials in the OS vault — log out inside the app or remove the credential entry there.)\n"
            "• storage & disk usage (read-only): proportional bar and breakdown of Tuishi core, tuishi-apps, external apps, "
            "requirements, backups, and largest apps."
        ),
        "help_title_4": "keyboard shortcuts",
        "help_body_4": (
            "• ctrl+q : Quit tuishi\n"
            "• ctrl+t : New home tab   |   ctrl+w : Close active tab\n"
            "• alt+← / alt+→ : Switch to previous / next tab (customizable in Settings)\n"
            "• f2 : Open Settings   |   f3 : Start / Stop active process\n"
            "• f4 : Toggle raw key mode   |   f5 : Refresh app lists\n"
            "• f6 / f11 : Toggle in-app fullscreen   |   ctrl+f6 : Launch native outer console\n"
            "• ← / → / ↑ / ↓ : Navigate columns, lists, cards, and modal dialogs\n"
            "• Tab / Shift+Tab / Enter / Esc : Navigate inside embedded TUI apps (e.g. ai-agent) or confirm/cancel modals\n"
            "All platform shortcuts can be customized under Settings -> Keyboard Shortcuts."
        ),
        "help_title_5": "requirements by operating system",
        "help_body_5": (
            "Separate requirement files are provided per OS (nothing is auto-installed; install only the file for your system):\n\n"
            "1) Windows — windows-requirements.txt\n"
            "  • Python 3.11+, Windows 10/11 (built-in ConPTY PseudoConsole; Windows Terminal recommended)\n"
            "  • Python libraries: textual>=0.50, rich>=13.0, wcwidth>=0.2, httpx>=0.24, rarfile>=4.1, "
            "psutil>=5.9, openai>=1.0, ddgs>=6.0, trafilatura>=1.6\n"
            "  • Optional tools: winget (auto-install in Scan), UnRAR / 7-Zip (for .rar extraction)\n"
            "  • Quick launcher: tuishi.bat (launches tuishi only, does not install packages)\n"
            "  • Install: pip install -r windows-requirements.txt\n\n"
            "2) Linux — linux-requirements.txt\n"
            "  • Python 3.11+ (built-in POSIX pty, termios, fcntl; no Windows-specific packages required)\n"
            "  • Distro packages: python3-pip, python3-venv, tar, unrar; shells from /etc/shells (bash/zsh/fish)\n"
            "  • Install: pip install -r linux-requirements.txt\n\n"
            "3) macOS — macos-requirements.txt\n"
            "  • Python 3.11+ (built-in POSIX pty, termios, fcntl) + optional Homebrew (brew install unar)\n"
            "  • Install: pip install -r macos-requirements.txt\n\n"
            "• Shared cross-platform file: requirements.txt"
        ),
        "settings_title": "settings",
        "settings_sec_appearance": "appearance, language & font style",
        "settings_lbl_lang": "interface language (instant)",
        "lang_opt_tr": "Turkish",
        "lang_opt_en": "English",
        "lang_pill_tr": "turkish",
        "lang_pill_en": "english",
        "settings_lbl_theme": "color palette (instant)",
        "settings_lbl_style": "font / text style (instant)",
        "settings_lbl_logo": "home menu logo / animation (instant)",
        "logo_opt_tuishi": "TUISHI (Default ASCII Logo)",
        "logo_opt_tuishi-anim": "TUISHI (Animated Light Wave)",
        "logo_opt_teto": "Kasane Teto (Scrolling Text Animation)",
        "logo_opt_miku": "Hatsune Miku (Scrolling Text Animation)",
        "style_search_ph": "search font style…",
        "style_no_results": "No matching font style found.",
        "settings_preview": (
            "[bold]Preview Heading[/bold]\n"
            "Regular text flow\n"
            "[italic]Italic emphasis[/italic]\n"
            "[dim]Secondary detail[/dim]\n"
            "$ tuishi --status ready"
        ),
        "settings_sec_keys": "keyboard shortcuts (press Enter to rebind)",
        "btn_reset_keys": "reset shortcuts to defaults",
        "modal_key_title": "assign new shortcut key",
        "modal_key_body": "Press the new key combination for '{action}' (Esc to cancel).",
        "scan_title": "app & requirement scanner",
        "scan_btn_rescan": "scan",
        "scan_btn_bulk": "download all missing",
        "scan_btn_fs": "fullscreen",
        "scan_btn_fs_exit": "exit fullscreen",
        "scan_scanning": "scanning local files, official repos, and requirements…",
        "scan_installing": "downloading requirements and configuring PATH…",
        "scan_summary_hdr": "{total} apps  |  ✓ ready: {ready}  |  ⚠ missing: {missing}  |  — no info: {not_found}",
        "scan_ready_apps": "✓ ready",
        "scan_missing_apps": "⚠ missing",
        "scan_not_found": "No results found",
        "scan_btn_download": "download requirements",
        "scan_all_installed": "✓ all requirements installed",
        "scan_no_reqs": "no extra requirements detected",
        "scan_none_label": "(none)",
        "mgr_title": "install / remove apps",
        "mgr_sec_install": "install new application",
        "mgr_lbl_cat": "target category",
        "mgr_cat_tuishi": "Tuishi Apps (tuishi-apps/)",
        "mgr_cat_external": "External Apps (apps/<os>/)",
        "mgr_lbl_os": "target operating system",
        "mgr_lbl_path": "source file or folder path (folder, .zip, .rar, .tar.gz, executable)",
        "mgr_path_ph": "e.g. C:\\Downloads\\app.zip  or  /home/user/app.tar.gz",
        "mgr_lbl_name": "folder name (optional — auto-detected if empty)",
        "mgr_name_ph": "optional folder name…",
        "mgr_btn_install": "install application",
        "mgr_inst_ok": "✓ '{name}' installed to: {path}",
        "mgr_inst_err": "✗ Install error: {err}",
        "mgr_sec_remove": "remove installed applications",
        "mgr_btn_remove": "remove",
        "mgr_rem_ok": "✓ '{name}' removed.",
        "mgr_rem_err": "✗ Remove error: {err}",
        "modal_scan_title": "scan newly installed app?",
        "modal_scan_body": "'{name}' was added! Would you like to run Scan now to check its source repository and missing requirements?",
        "modal_scan_yes": "yes, start scan",
        "modal_scan_no": "no, later",
        "modal_rem_title": "permanently delete app",
        "modal_rem_body": "'{name}' ({path}) will be permanently deleted. Continue?",
        "modal_rem_yes": "yes, delete",
        "gh_title": "github tui apps",
        "gh_btn_refresh": "scan / refresh",
        "gh_btn_lists": "add / remove repo lists",
        "gh_search_ph": "search app or repo…",
        "gh_loading_index": "scanning configured TUI repositories…",
        "gh_loading_rel": "checking releases for {os}… ({done}/{total} · {matched} compatible)",
        "gh_summary_done": "{matched} {os}-compatible apps with release assets (from {total} repos)",
        "gh_summary_cached": "✓ {matched} {os}-compatible apps loaded from saved scan ({ts} · click 'scan / refresh' to update)",
        "gh_new_badge": "[NEW] ",
        "gh_btn_download": "download ({count})",
        "gh_no_matches": "No apps with matching release assets found for the selected OS or filter.",
        "gh_rel_modal_title": "{name} — Releases ({tag})",
        "gh_rel_modal_body": "Select a release asset to download (target: apps/{os}/):",
        "gh_rel_dl_btn": "download & install",
        "gh_lists_title": "curated github tui repositories",
        "gh_lists_hint": "Stored in: tuishi_settings.json -> github_curated_lists",
        "gh_lists_ph": "https://github.com/owner/repo or owner/repo…",
        "gh_lists_add": "add",
        "gh_lists_remove": "remove",
        "gh_lists_defaults": "restore defaults",
        "gh_lists_save": "save & scan",
        "gh_lists_invalid": "Invalid GitHub repo (e.g. owner/repo or https://github.com/owner/repo).",
        "gh_lists_dup": "This repository is already in the list.",
        "gh_lists_empty": "List is empty. Add at least one repository or restore defaults.",
        "gh_req_modal_title": "{name} — requirements check",
        "gh_req_modal_body": "Requirements detected for '{name}'. Would you like to install the missing dependencies?",
        "gh_req_already": "already installed",
        "gh_req_missing": "not installed",
        "gh_req_missing_total": "Estimated missing download size: {size}",
        "gh_req_installed_total": "Installed requirement footprint: {size}",
        "gh_req_btn_install": "download requirements",
        "gh_req_btn_skip": "skip (app installed)",
        "gh_req_btn_done": "done",
        "gh_stat_updated": "Updated {when}",
        "gh_stat_just_now": "just now",
        "gh_stat_mins_ago": "{n} minutes ago",
        "gh_stat_hours_ago": "{n} hours ago",
        "gh_stat_days_ago": "{n} days ago",
        "settings_sec_os": "operating system detection",
        "settings_lbl_os": "active platform target (auto-detect or manual override)",
        "os_opt_auto": "Auto-Detect (Detected: {host})",
        "os_btn_redetect": "re-detect operating system",
        "os_redetect_status": "✓ Detected host OS: {host} (active folder: apps/{active}/)",
        "term_pick_title": "select terminal / shell",
        "term_pick_body": "{count} available shells/terminals detected on your system. Which one would you like to open?",
        "scan_est_missing": "est. missing size: {size}",
        "settings_sec_disk": "storage & disk usage",
        "settings_hint_disk": "Read-only info — total space occupied on disk by Tuishi, installed apps, and requirements.",
        "disk_loading": "calculating disk usage…",
        "disk_core": "Tuishi core + cache",
        "disk_tuishi_apps": "Tuishi apps (tuishi-apps)",
        "disk_external_apps": "External apps (apps)",
        "disk_reqs": "Requirements (downloaded / linked)",
        "disk_backups": "Factory backups (.tuishi_factory_defaults)",
        "disk_total": "Total Disk Footprint",
        "disk_top_apps": "Largest apps",
        "disk_apps_unit": "apps",
        "disk_reqs_unit": "pkgs/tools",
        "gh_dl_start": "downloading: {asset} -> apps/{os}/…",
        "gh_dl_done": "✓ '{name}' installed to: {path}",
        "gh_dl_err": "✗ Download/install error: {err}",
        "settings_sec_launch": "launch behavior",
        "settings_lbl_launch_mode": "default app launch mode",
        "launch_opt_embedded": "Embedded Terminal (ConPTY / Output Stream)",
        "launch_opt_fullscreen": "Fullscreen (In-App)",
        "settings_welcome_on": "show welcome screen on startup: on",
        "settings_welcome_off": "show welcome screen on startup: off",
        "settings_sec_configs": "app configurations",
        "settings_hint_configs": (
            "Clears runtime .config / .state / config.json files for all external apps under apps/ "
            "and restores original factory defaults."
        ),
        "btn_reset_tuishi_defaults": "reset tuishi defaults (EN · Private · Wave)",
        "defaults_restored_fmt": "✓ Default tuishi settings restored (English · Tuishi Private · Animated Wave).",
        "btn_reset_configs": "reset configs (factory defaults)",
        "modal_reset_title": "reset to factory defaults",
        "modal_reset_body": (
            "Runtime configurations (.config, .state, runtime config.json) for all apps under apps/ "
            "will be removed and original default config files restored. Continue?"
        ),
        "modal_cancel": "cancel",
        "modal_confirm": "yes, reset",
        "reset_done_fmt": "✓ reset complete: {apps} apps, {dirs} folders cleaned, {files} files restored.",
        "msg_no_exe": "No executable found for '{name}'.",
        "msg_starting": "starting: {cmd}",
        "msg_started": "process active → {text}",
        "msg_exited": "process exited (code: {code}).",
        "msg_stopping": "stopping process...",
        "msg_raw_on": "raw key mode on (press F4 to exit).",
        "msg_no_proc": "no active process; press 'start (embedded)' first.",
        "msg_fs_start": "starting native console: {name}",
        "msg_fs_err": "native console error: {err}",
        "msg_fs_done": "native console exited (code: {code}).",
        "bind_new_tab": "New",
        "bind_close_tab": "Close",
        "bind_prev_tab": "Prev Tab",
        "bind_next_tab": "Next Tab",
        "bind_search": "Search",
        "bind_settings": "Settings",
        "bind_toggle_proc": "Start/Stop",
        "bind_raw": "Raw",
        "bind_refresh": "Refresh",
        "bind_fullscreen": "Full",
        "bind_native": "Console",
        "bind_quit": "Quit",
    },
}


def tr(lang: str, key: str, **kwargs: object) -> str:
    """Lookup localized text for lang ('tr' or 'en'), formatting kwargs if given."""
    table = TRANSLATIONS.get(lang, TRANSLATIONS["tr"])
    text = table.get(key) or TRANSLATIONS["tr"].get(key, key)
    return text.format(**kwargs) if kwargs else text
