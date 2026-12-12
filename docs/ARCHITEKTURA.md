# Lite Clip – jak to funguje uvnitř

Technické poznámky pro ty, kdo chtějí kód číst nebo upravovat. Popis pro hráče je v [README](../README.md).

## Cesta obrazu a zvuku

```
ddagrab (GPU) ─► scale_d3d11 ─► h264_nvenc ─┐
WASAPI loopback ─► AudioTimeline ─► \\.\pipe ┼─► ffmpeg segment muxer ─► seg_000..NNN.ts (kruh na disku)
mikrofon (volitelně) ─► AudioTimeline ─► pipe ┘                         segments.csv (start/konec každého)
F8 ─► počká, až se zavře segment s okamžikem stisku ─► concat:a.ts|b.ts|… ─► "Hra 2026-10-28 18-41-03.mp4"
```

Místo `h264_nvenc` se podle grafiky vybere `h264_amf` (AMD), `h264_qsv` (Intel) nebo `libx264` (procesor). Každý kodér se při startu krátce vyzkouší (`ffcmd.encoder_works`), vezme se první, který opravdu funguje.

- **Synchronizace:** video má časová razítka podle reálného času (`-use_wallclock_as_timestamps 1 -itsoffset -t0` + `-copyts`). Zvuk skládá `timeline.AudioTimeline` na stejné hodiny: mezery vyplní tichem, překryvy ořízne a výsledek posílá do ffmpeg přes named pipe. WASAPI loopback v tichu neposílá nic, proto je ta osa potřeba. Změřený posun obrazu a zvuku je ±20 ms bez driftu.
- **Spojování:** segmenty se spojují bajtově přes protokol `concat:`. Concat *demuxer* posouvá každý soubor o jeho délku a ujíždí o ~40 ms na segment.
- **Výběr segmentů:** podle `segments.csv` od ffmpeg, ne podle času souborů. Ten je na začátku záznamu nespolehlivý, protože ffmpeg zapíše několik segmentů naráz.
- **Klávesa:** `RegisterHotKey`, žádný keyboard hook, takže anti-cheat nemá co řešit. Hry s Raw Input `WM_HOTKEY` spolknou, proto vedle běží záložní polling `GetAsyncKeyState`.
- **Watchdog:** když ffmpeg spadne, restartuje ho s backoffem. Restartuje i při změně výchozího zvukového zařízení (Core Audio přes ctypes).
- **Discord:** `media.prepare_for_discord` spočítá bitrate z limitu (10/50/500 MB), zmenší rozlišení a fps podle rozpočtu a zakóduje na grafice (fallback je CPU). Zmenšená kopie má stejný název jako clip a je v cache. Do schránky jde jako `CF_HDROP`, stejně jako Ctrl+C v Průzkumníku.
- **Úsporné ukládání** (nastavení `compact`, výchozí zapnuto): hned po uložení se clip ve vlákně `compact` překóduje přes `media.compact_clip` na stejnou verzi jako pro Discord, jen s rozpočtem `min(limit Discordu, 10 MB)`, a ta originál **nahradí**. Místo 30–40 MB tak na disku zůstane ≤ 10 MB a „→ Discord“ ho jen zkopíruje. Zmenšená verze vzniká jako `<clip>.mp4.part` vedle originálu a přes něj se přesune až hotová. Když kódování selže, originál zůstane. Když má clip otevřený přehrávač, přesun se ~2 minuty zkouší znovu a pak to vzdá (originál zůstane). „→ Discord“, „Otevřít“ i „smazat“ počkají, než zmenšování doběhne, a u clipu se mezitím ukazuje „zmenšuje se…“. Fronta jde po jednom clipu. Staré clipy se nepřevádějí. Zbytky `.part` po pádu se smažou při startu.
- **Automatické clipy** (nastavení `auto_clip`, výchozí zapnuto, `autoclip.py`): po zabití se clip uloží sám, bez F8. Jen z oficiálních lokálních zdrojů, nic nečte paměť hry ani obrazovku, takže anti-cheat nemá co řešit:
  - **League of Legends:** Live Client Data API (`https://127.0.0.1:2999/liveclientdata/eventdata`, běží jen během hry). Vlákno `lol-events` se ptá každou sekundu, mimo hru každé 3 s. Počítá `ChampionKill`, `Multikill` (Double…Pentakill) a `Ace`, kde jsi zabíjel ty (Riot ID se porovnává bez `#TAG`). Killy z doby před připojením se přeskočí.
  - **CS2:** Game State Integration. Do `…\Counter-Strike Global Offensive\game\csgo\cfg` v každé Steam knihovně se zapíše `gamestate_integration_liteclip.cfg` a hra pak sama posílá stav na `POST /gsi/cs2`. Token pro CS2 je v těle požadavku (hra neumí naši hlavičku) a je stálý (`gsi_token` v datech). Počítají se jen tvoje killy (při spectatu po smrti hra posílá cizího hráče), ne warmup. Název podle killů v kole: 2K, 3K, 4K, Ace. CS2 cfg načítá jen při startu. Vypnutí cfg zase smaže.
  - Clip končí 4 s po posledním killu. Killy těsně za sebou se slijí do jednoho clipu s nejlepším názvem („CS2 – 3K 2026-12-12 20-11-03.mp4“, „League of Legends – 3 kills …“), ale nejdéle tak, aby první kill zůstal v clipu (délka clipu − 3 s).
  - Valorant, Fortnite, Apex a další veřejné lokální API pro události nemají, tam zůstává F8.
- **Mazání:** jen do koše.

## Procesy a paměť

Jádro (`app.py`: lišta, klávesa, zvuk, API) a ffmpeg běží pořád. Okno je samostatný proces (`ui.py`, pywebview/WebView2) a jeho ~100 MB po zavření úplně zmizí. Druhé spuštění appky jen vytáhne okno té běžící.

Změřeno na RTX 4070 Laptop, 4K monitor nahrávaný jako 1080p60, zavřené okno:

| proces | RAM (working set) |
|---|---|
| jádro (Python) | ~45–60 MB |
| ffmpeg (záznam přes NVENC) | ~95–100 MB |

Buffer neleží v RAM, ale na disku (`%LOCALAPPDATA%\LiteClip\buffer`): kruh 1sekundových segmentů, který se sám přepisuje. Nativní 4K bez zmenšení stojí ffmpeg ~180 MB.

## Hledání ffmpeg

Potřeba je build s `ddagrab` (ffmpeg 6.1+). ffmpeg 8+ umí `scale_d3d11` a zmenšuje 4K na 1080p přímo na grafice. Hledá se na PATH, v `bin/ffmpeg.exe` vedle appky, v `C:\ffmpeg\bin`, v Kdenlive a ve WinGet. Cestu jde zadat i ručně v nastavení (`ffmpeg`). Výsledek hledání se ukládá do `probe.json`, takže další start je rychlý.

## Soubory

| co | kde |
|---|---|
| nastavení | `%APPDATA%\LiteClip\settings.json` |
| buffer, náhledy, cache pro Discord, log | `%LOCALAPPDATA%\LiteClip\` |
| clipy | `Videa\Clipy` (jde změnit) |

`LITECLIP_HOME=<složka>` přesune nastavení i data do jedné složky (přenosný nebo testovací běh). Ručně upravené `settings.json` nic nerozbije: neznámé hodnoty nebo hodnoty mimo rozsah se tiše vrátí na výchozí (`config.sanitize`).

API běží jen na `127.0.0.1:9981`. Každé volání potřebuje token vygenerovaný při startu a hlavička `Host` musí být naše (ochrana proti DNS rebindingu). Výjimka je `POST /gsi/cs2` pro CS2: ten má vlastní stálý token v těle požadavku a umí jen nahlásit kill.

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
| `autoclip.py` | automatické clipy: LoL Live Client API, CS2 Game State Integration, slévání killů do jednoho clipu |
| `clips.py` | jména clipů podle hry, seznam, výběr segmentů, plán pro Discord |
| `hotkey.py` | parsování „Alt+F10“ a `RegisterHotKey` vlákno + záložní polling `GetAsyncKeyState` |
| `winutil.py` | schránka, popředí okna, paměť procesů, autostart, koš |
| `server.py` | lokální HTTP API pro okno |
| `ui.py` + `web/` | okno (pywebview) |
| `tools/build_exe.py` | PyInstaller build do `dist/LiteClip/` |
| `tools/fetch_fonts.py` | stáhne Fraunces + Space Mono do `web/fonts` (OFL) |

## Build .exe

```bash
pip install pyinstaller
python tools/build_exe.py  # → dist/LiteClip/LiteClip.exe (~80 MB složka)
```

Záměrně jedna složka, ne jedno exe: jednosouborové exe se při každém startu rozbaluje do `%TEMP%` a okno je druhý proces téhož exe, takže by se rozbalovalo dvakrát. Jedno exe dělá jádro i okno (`LiteClip.exe --ui <url>`), autostart spouští `LiteClip.exe --hidden`. ffmpeg uvnitř není. Když ho chceš přibalit, dej ho do `dist/LiteClip/bin/ffmpeg.exe`.

## Testy

```bash
python -m unittest discover -s tests -t .
```

`*_live` testy nahrávají skutečnou plochu a zvuk (~1 min celkem) a bez ffmpeg se přeskočí. Test klávesy mačká přes `SendInput` neexistující kombinace s F21–F24. Test schránky si obsah schránky obnoví.
