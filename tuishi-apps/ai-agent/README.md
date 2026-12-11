# agent-harness

kendi sunucunda dönen, tek kişilik küçük bir yapay zeka ajanı. OpenAI uyumlu herhangi bir endpoint (llama.cpp, vLLM, Ollama ya da API) ile çalışıyor. arayüzü Textual ile terminal üzerinden. kabuk, dosya, web, hafıza, günlük, yetenek (skill) ve istek (request) araçları var. modelini seç, ismini koy, çalıştır.

## kurulum ve çalıştırma

1. python 3.11+ lazım.
   ```bash
   # mac / linux
   python -m venv .venv && .venv/bin/pip install -r requirements.txt
   # windows
   python -m venv .venv ; .venv\Scripts\pip install -r requirements.txt
   ```
   Windows kullanıyorsan Windows Terminal kullan, yoksa renkler ve unicode sorun çıkarır. `bash` aracı orada cmd.exe üzerinden döner.

2. ayarlar: `config.example.json`'ı `config.json` yapıp düzenle ya da direkt başlatıp dashboard'daki formdan hallet.

3. başlat:
   ```bash
   .venv/bin/python tui.py
   ```

4. ilk kurulum: `2`'ye basıp pano sekmesine git. ajan ismi, API linki ve promptları oradan doldurup kaydet. yeniden başlatmaya gerek yok, anında uygulanır.

## ayarlar (`config.json`)

```json
{
  "agent_name": "Aria",
  "user_name": "Sam",
  "api": {
    "base_url": "http://localhost:8080",
    "api_key": "not-needed",
    "model": "local",
    "extra_body": {}
  },
  "services": {
    "search_url": "",
    "fetch_url": "",
    "helper_url": ""
  }
}
```

- `agent_name` / `user_name`: sohbette ve promptlarda kullanılır.
- `api.base_url`: sunucu adresi (istemci sonuna `/v1` ekler).
- `api.api_key`: anahtar. yerel sunucularda `not-needed` yeter.
- `api.model`: gönderilen model adı.
- `api.extra_body`: sunucuya aktarılan ekstra parametreler (örn. thinking modu).
- `services.*`: override ayarları.
  - `web_search` varsayılan olarak DuckDuckGo kullanır. SearXNG gibi bir şey istiyorsan `search_url`'i ayarla.
  - `fetch_url` varsayılan olarak çalışır, daha iyi ayıklama için `trafilatura` kurabilirsin. kendi mikroservisin varsa ona yönlendir.
  - `helper_url` bir alt-ajan modeli bağlayana kadar kapalıdır.

`config.json` gitignore'ludur.

## kimlik ve promptlar

- `prompts/persona.md`: kim olduğu, ses tonu ve duruşu.
- `prompts/environment.md`: hangi araçlara sahip olduğu ve nasıl çalışması gerektiği.
- `prompts/helper.md`: yardımcı ajan ayarları.

bunları dosyalardan veya panodan düzenleyebilirsin.

## dosya yapısı

- `core.py`: model istemcisi, araç yönetimi, promptlar, hafıza ve sıkıştırma. UI'dan bağımsız çalışır.
- `tui.py`: Textual arayüzü (sekmeler, slash komutları).
- `agent.py`: giriş noktası.
- `memory/`: kalıcı notlar (`self.md`, `user.md`). her oturumda yüklenir.
- `journal/`, `requests/`, `skills/`: ajanın kendi çalışma alanı.
- `state/`: geçmiş ve istatistikler. gitignore'lu.

## slash komutları

`/new` `/clear` `/sessions` `/resume <n>` `/name <text>` `/compact` `/rewind [n]` `/thinking [on|off]` `/template [on|off]` `/wandering [on|off]` `/bible [on|off]` `/zen` `/last` `/help`
