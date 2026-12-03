# Lite Clip

Lehčí Medal. Běží v liště, pořád drží posledních pár sekund obrazovky a po zmáčknutí **F8** uloží clip. U clipu je tlačítko **→ Discord**: zkopíruje soubor do schránky a v Discordu stačí dát `Ctrl+V`. Když je clip větší než limit Discordu, nejdřív se sám zmenší.

Nic víc: žádný účet, feed, editor ani overlay.

## Spuštění

```bash
pip install -r requirements.txt
python app.py              # otevře okno + ikonku v liště
pythonw app.py --hidden    # jen lišta (tohle spouští autostart)
run.bat                    # to samé bez konzole
```

### Jako .exe

```bash
pip install pyinstaller
python tools/build_exe.py  # → dist/LiteClip/LiteClip.exe (~80 MB složka)
```

Celá složka `dist/LiteClip` je appka, jde zkopírovat kamkoliv. Jedno exe dělá jádro i okno (`LiteClip.exe --ui <url>`), autostart pak spouští `LiteClip.exe --hidden`. ffmpeg uvnitř není, hledá se stejně jako jinde, navíc v `dist/LiteClip/bin/ffmpeg.exe`.

Potřebuje **ffmpeg s `ddagrab`** (ffmpeg 6.1+). Ideální je ffmpeg 8+, ten umí `scale_d3d11` a zmenšuje 4K na 1080p přímo na grafice. Najde se sám na PATH, v `bin/ffmpeg.exe`, `C:\ffmpeg\bin`, v Kdenlive nebo ve WinGet. Jinak ho nainstaluj přes `winget install Gyan.FFmpeg` nebo zadej cestu do `ffmpeg` v nastavení. Výsledek hledání se ukládá do `probe.json`, takže další start je rychlý.

Okno je samostatný proces (`ui.py`, pywebview/WebView2) a jeho ~100 MB po zavření úplně zmizí. Nahrávání dál běží v liště. Druhé spuštění appky jen vytáhne okno té běžící.

## Kolik to žere

Změřeno na RTX 4070 Laptop, 4K monitor nahrávaný jako 1080p60 a zavřené okno:

| proces | RAM (working set) |
|---|---|
| jádro (Python: lišta, klávesa, zvuk, API) | ~45–60 MB |
| ffmpeg (záznam přes NVENC) | ~95–100 MB |

Medal má běžně stovky MB. Buffer neleží v RAM, ale na disku (`%LOCALAPPDATA%\LiteClip\buffer`): kruh 1sekundových segmentů, který se sám přepisuje. Nativní 4K bez zmenšení stojí ffmpeg ~180 MB.

## Jak to funguje

```
ddagrab (GPU) ─► scale_d3d11 ─► h264_nvenc ─┐
WASAPI loopback ─► AudioTimeline ─► \\.\pipe ┼─► ffmpeg segment muxer ─► seg_000..NNN.ts (kruh na disku)
mikrofon (volitelně) ─► AudioTimeline ─► pipe ┘                         segments.csv (start/konec každého)
F8 ─► počká, až se zavře segment s okamžikem stisku ─► concat:a.ts|b.ts|… ─► "Hra 2026-10-28 18-41-03.mp4"
```

- **Synchronizace:** video má časová razítka podle reálného času (`-use_wallclock_as_timestamps 1 -itsoffset -t0` + `-copyts`). Zvuk skládá `timeline.AudioTimeline` na stejné hodiny: mezery vyplní tichem, překryvy ořízne a výsledek posílá do ffmpeg přes named pipe. WASAPI loopback v tichu neposílá nic, proto je ta osa potřeba. Změřený posun obrazu a zvuku je ±20 ms bez driftu.
- **Spojování:** segmenty se spojují bajtově přes protokol `concat:`. Concat *demuxer* posouvá každý soubor o jeho délku a ujíždí o ~40 ms na segment.
- **Výběr segmentů:** podle `segments.csv` od ffmpeg, ne podle času souborů. Ten je na začátku záznamu nespolehlivý, protože ffmpeg zapíše několik segmentů naráz.
- **Klávesa:** `RegisterHotKey`, žádný keyboard hook, takže anti-cheat nemá co řešit.
- **Watchdog:** když ffmpeg spadne, restartuje ho s backoffem. Restartuje i při změně výchozího zvukového zařízení (Core Audio přes ctypes).
- **Discord:** `media.prepare_for_discord` spočítá bitrate z limitu (10/50/500 MB), zmenší rozlišení a fps podle rozpočtu a zakóduje na grafice (fallback je CPU). Zmenšená kopie má stejný název jako clip a je v cache. Do schránky jde jako `CF_HDROP`, stejně jako Ctrl+C v Průzkumníku.
- **Mazání:** jen do koše.

## Soubory

| co | kde |
|---|---|
| nastavení | `%APPDATA%\LiteClip\settings.json` |
| buffer, náhledy, cache pro Discord, log | `%LOCALAPPDATA%\LiteClip\` |
| clipy | `Videa\Clipy` (jde změnit) |

`LITECLIP_HOME=<složka>` přesune nastavení i data do jedné složky (přenosný nebo testovací běh).

API běží jen na `127.0.0.1:9981`. Každé volání potřebuje token vygenerovaný při startu a hlavička `Host` musí být naše (ochrana proti DNS rebindingu).

## Moduly

| soubor | co dělá |
|---|---|
| `app.py` | vstup: jedna instance, lišta (pystray), logování |
| `core.py` | lepidlo: nastavení, nahrávání, klávesa, akce pro okno |
| `recorder.py` | ffmpeg proces, named pipes, watchdog, `save()` |
| `audio.py` | WASAPI zachytávání, `PipeFeed`, výchozí zařízení přes Core Audio |
| `timeline.py` | zvuk na hodinách reálného času (čistá logika) |
| `ffcmd.py` | hledání ffmpeg, schopnosti buildu, všechny příkazové řádky |
| `media.py` | náhledy a zmenšení pro Discord |
| `clips.py` | jména clipů podle hry, seznam, výběr segmentů, plán pro Discord |
| `hotkey.py` | parsování „Alt+F10“ a `RegisterHotKey` vlákno + záložní polling `GetAsyncKeyState` (hry s Raw Input `WM_HOTKEY` spolknou) |
| `winutil.py` | schránka, popředí okna, paměť procesů, autostart, koš |
| `server.py` | lokální HTTP API pro okno |
| `ui.py` + `web/` | okno (pywebview) |
| `tools/fetch_fonts.py` | stáhne Fraunces + Space Mono do `web/fonts` (OFL) |

## Testy

```bash
python -m unittest discover -s tests -t .
```

`*_live` testy nahrávají skutečnou plochu a zvuk (~1 min celkem) a bez ffmpeg se přeskočí. Test klávesy mačká přes `SendInput` neexistující kombinace s F21–F24. Test schránky si obsah schránky obnoví.
