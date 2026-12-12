# Lite Clip

**Zmáčkneš F8 a máš uložených posledních 30 sekund hry. Klikneš na „→ Discord“, v Discordu dáš Ctrl+V a je to tam.**

Lite Clip je malá appka pro Windows, která sedí v liště a pořád drží posledních pár sekund obrazovky aj i se zvukem. Když se ve hře stane něco, co chceš ukázat kámošům, prostě zmáčkneš klávesu a clip je uložený. Žádný účet, žádný feed, žádný overlay přes hru, žádné reklamy… jenom clipy.

<p align="center"><img src="docs/screenshot.webp" width="460" alt="Okno Lite Clip se seznamem clipů a tlačítky → Discord"></p>

## Proč to vůbec používat?

Protože většina clip appek dneska dělá strašně moc věcí najednou. Chtějí po tobě účet, mají vlastní sociální síť, cpou overlay do hry, běží na pozadí s několika procesy a sežerou docela hodně paměti, a to všechno jenom proto, abys jsi mohl poslat 30 sekund do Discordu. Lite Clip dělá jenom tu jednu věc a snaží se ji dělat dobře.

Konkrétně :

- **Je lehký.** Nahrávání bere dohromady kolem 150 MB RAM (jádro ~50 MB, ffmpeg ~100 MB). Záznam se kóduje na grafické kartě, takže hra skoro nic nepozná. Buffer neleží v paměti, ale na disku jako kruh malých souborů, který se sám přepisuje.
- **Clip se vejde do Discordu sám od sebe.** Každý nový clip se hned po uložení zmenší pod limit Discordu (10 MB bez Nitra) a tlačítko „→ Discord“ ho jen zkopíruje do schránky. Žádné hledání, kde je soubor, žádné ruční zmenšování v jiném programu, žádné „soubor je moc velký“.
- **Nic neposílá na internet.** Appka nemá účet ani server, kam by něco odesílala. Okno mluví jen s jádrem na `127.0.0.1` a clipy zůstanou u tebe ve složce.
- **Anti-cheat nemá co řešit.** Klávesa je obyčejná systémová zkratka (`RegisterHotKey`), ne keyboard hook. Nic nečte paměť hry, nic se nevkládá do hry.
- **Umí clipnout kill sám.** V League of Legends a CS2 se clip uloží sám po zabití, přes oficiální rozhraní, které ty hry samy nabízejí. Víc o tom dole.
- **Je to open source.** Jestli nevěříš, co appka dělá, můžeš si to přečíst. Je to pár souborů v Pythonu.

Co tam naopak záměrně není: editor videa, cloud, sdílení přes odkaz, overlay, profil, žebříčky a atd… Jestli tohle potřebuješ, tak Lite Clip asi není pro tebe, a to je v pohodě.

## Co potřebuješ

| co | poznámka |
|---|---|
| Windows 10 nebo 11 | jinde to nepoběží, záznam jde přes Desktop Duplication |
| ffmpeg 6.1 nebo novější | musí umět `ddagrab`, nejlíp ffmpeg 8+. Nejrychlejší cesta: `winget install Gyan.FFmpeg` |
| grafická karta | NVIDIA (NVENC), AMD (AMF) i Intel (Quick Sync). Bez nich to jede na procesoru, ale hra to pak víc pocítí |
| WebView2 | ve Windows 11 je, ve většině Windows 10 taky |

ffmpeg si appka najde sama (PATH, WinGet, `C:\ffmpeg\bin`, Kdenlive, `bin\ffmpeg.exe` vedle appky). Jestli ho má někde jinde, cesta se dá zadat v nastavení.

## Instalace

### Hotové .exe

1. Stáhni si `LiteClip.zip` ze stránky [Releases](../../releases).
2. Rozbal ho kamkoliv, třeba do `C:\Programy\LiteClip`. Celá složka je appka, nic se neinstaluje.
3. Spusť `LiteClip.exe`.

Jestli nemáš ffmpeg, buď ho nainstaluj přes `winget install Gyan.FFmpeg`, nebo ho dej do `LiteClip\bin\ffmpeg.exe`.

### Ze zdrojáku

```bash
git clone https://github.com/Voku199/liteclip.git
cd liteclip
pip install -r requirements.txt
python app.py              # okno + ikonka v liště
pythonw app.py --hidden    # jen lišta, bez okna
run.bat                    # to samé bez konzole
```

Zkoušeno na Pythonu 3.13.

## Jak se to používá

1. Spustíš appku. V liště se objeví ikonka a nahrávání běží.
2. Hraješ. Když se stane něco dobrého, zmáčkneš **F8**.
3. Clip se uloží do `Videa\Clipy` a pojmenuje se podle hry, třeba `Hra 2026-10-28 18-41-03.mp4`.
4. V okně u clipu klikneš na **→ Discord** a v Discordu dáš **Ctrl+V**. Hotovo.

Okno jde zavřít, nahrávání dál běží v liště a okno po sobě nenechá v paměti nic. Z okna jde nahrávání aj i pozastavit, uložit clip tlačítkem, otevřít složku nebo clip smazat (jde do koše, ne natrvalo).

## Automatické clipy

Některé hry samy nabízejí oficiální rozhraní, přes které řeknou, co se ve hře děje. Lite Clip ho poslouchá a po tvém killu uloží clip sám, ani nemusíš mačkat F8.

**League of Legends** posílá události přes svoje Live Client Data API, které běží jen během hry. Clipne se kill, multikill (double až pentakill) a ace, ale jen tvoje, ne cizí.

**CS2** používá Game State Integration. Lite Clip do složky s configy CS2 zapíše malý soubor a hra pak sama hlásí, co se děje. CS2 ten soubor načítá jen při startu, takže když hru máš zrovna puštěnou, musíš ji jednou restartovat. Clip se pojmenuje podle killů v kole, třeba `CS2 – 3K 2026-12-12 20-11-03.mp4`.

Killy těsně za sebou se spojí do jednoho clipu, takže z triple killu nemáš tři skoro stejná videa. Valorant, Fortnite, Apex a další hry žádné takové veřejné rozhraní nemají, tam zůstává F8. Automatické clipy jdou v nastavení vypnout.

## Nastavení

| co | možnosti | výchozí |
|---|---|---|
| klávesa | cokoliv, třeba `F8`, `Alt+F10` | `F8` |
| délka clipu | 15 / 30 / 60 / 120 s | 30 s |
| kvalita | eco / normal / high | normal |
| fps | 30 / 60 | 60 |
| rozlišení | nativní / 1080p / 720p | 1080p |
| monitor | kterýkoliv připojený | první |
| mikrofon | zapnutý / vypnutý | vypnutý |
| limit Discordu | 10 MB (bez Nitra) / 50 MB / 500 MB (Nitro) | 10 MB |
| úsporné ukládání | clip se po uložení zmenší pro Discord | zapnuté |
| automatické clipy | LoL, CS2 | zapnuté |
| složka na clipy | kamkoliv | `Videa\Clipy` |
| spouštět s Windows | ano / ne | ne |

## Kolik to žere

Změřeno na notebooku s RTX 4070, 4K monitor nahrávaný jako 1080p60, okno zavřené :

| proces | RAM |
|---|---|
| jádro (lišta, klávesa, zvuk) | ~45–60 MB |
| ffmpeg (záznam na grafice) | ~95–100 MB |

Okno si vezme dalších ~100 MB, ale jen dokud je otevřené. Buffer na disku má při výchozím nastavení nejvíc ~80 MB (při kvalitě high a 120 s až ~500 MB) a jeden uložený clip má s úsporným ukládáním do 10 MB.

## Časté otázky

**Můžu dostat ban kvůli anti-cheatu?**
Lite Clip nesahá do hry. Neposlouchá klávesnici přes hook, nečte paměť hry, nekreslí do ní overlay. Obraz bere stejně jako sdílení obrazovky ve Windows. Automatické clipy používají jenom rozhraní, které Riot a Valve samy nabízejí pro tyhle účely. Stoprocentní záruku ti ale nikdo nedá, ani u jiných appek.

**Proč je můj clip menší, než jsem čekal?**
To je úsporné ukládání. Clip se po uložení zmenší pod limit Discordu a originál nahradí, tak aby se ti nezaplnil disk a „→ Discord“ fungoval okamžitě. Jestli chceš plnou kvalitu, vypni ho v nastavení. Když zmenšení z nějakého důvodu selže, originál zůstane.

**Mám AMD / Intel grafiku, půjde to?**
Půjde. Appka při startu vyzkouší, který kodér na tvém počítači opravdu funguje, a vezme první funkční. Když žádný hardwarový nejde, nahrává na procesoru.

**Kam se ukládají věci?**
Clipy do `Videa\Clipy` (jde změnit), nastavení do `%APPDATA%\LiteClip`, buffer a náhledy do `%LOCALAPPDATA%\LiteClip`. Odinstalace = smazat složku s appkou a tyhle dvě složky.

**Proč je appka česky?**
Protože vznikla pro mě a kámoše. Překlad by šel přidat, jestli o to bude zájem.

## Pro vývojáře

Jak to funguje uvnitř (synchronizace zvuku s obrazem, proč se segmenty spojují přes `concat:` a ne concat demuxer, watchdog, API a atd…) je popsané v [docs/ARCHITEKTURA.md](docs/ARCHITEKTURA.md).

```bash
python -m unittest discover -s tests -t .   # testy
python tools/build_exe.py                     # build dist/LiteClip/ (pip install pyinstaller)
```

Testy `*_live` nahrávají skutečnou plochu a zvuk a bez ffmpeg se přeskočí.

## Licence

[MIT](LICENSE). Fonty Fraunces a Space Mono v `web/fonts` jsou pod SIL Open Font License.

---

### In English

Lite Clip is a tiny replay buffer for Windows. It sits in the tray, keeps the last 30 seconds of your screen and audio, and saves a clip when you press F8. Every clip is shrunk to fit Discord's upload limit, and the "→ Discord" button puts it on the clipboard, so you just Ctrl+V it into a chat. It auto-clips your kills in League of Legends and CS2 through the games' official local APIs. Around 150 MB of RAM while recording, hardware encoding on NVIDIA/AMD/Intel, no account, no overlay, nothing sent to the internet. Needs Windows 10/11 and ffmpeg 6.1+ with `ddagrab`. The UI is Czech for now.
