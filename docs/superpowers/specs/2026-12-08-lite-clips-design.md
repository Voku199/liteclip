# Lite clipy: zmenšit hned po uložení

## Proč
Clip má teď 30–40 MB (H.264 z nahrávání, až 16 Mbit/s). Má zabírat jen kolem 5–10 MB a Discord se tím nesmí zhoršit.

## Co se postavilo
Hned po F8 se clip v pozadí překóduje na verzi pro Discord a ta **nahradí originál**. Na disku pak zůstane jen malý H.264 soubor. Přehrávač ho pouští přímo a „→ Discord“ ho jen zkopíruje do schránky, protože se už vejde pod limit (`prepare_for_discord` vrátí zdroj).

## Postupy, které padly do úvahy
1. **Zvoleno:** hned po uložení přepsat clip na verzi pro Discord. Discord má stejnou kvalitu jako dřív a tlačítko je okamžité.
2. HEVC/AV1 kolem 5 MB. Zamítnuto: Discord tyhle kodeky spolehlivě nepřehraje, takže by se musel znovu překódovat už zmenšený clip a vypadal by hůř.
3. Nechat chvíli plnou kvalitu a zmenšit později. Zamítnuto, uživatel chce šetřit místo hned.

Postup „malý → při přehrání velký → malý“ nejde, zmenšení je ztrátové a nevratné.

## Pravidla
- **Velikost:** rozpočet je `min(discord_mb, 10)` MB a počítá se ze stejného `discord_plan` + `compress_cmd` jako dnes. Při limitu 10 MB je tedy výsledek bajtově stejný jako dnešní kopie pro Discord. *(moje rozhodnutí)* Uživatel s limitem 50/500 MB taky dostane 10MB clip a Discord pak pošle ten. Kdo chce originál, vypne si to v nastavení.
- **Nastavení:** nový přepínač `compact` („Úsporné ukládání“), výchozí **zapnuto**. Když je vypnutý, chová se appka jako dnes. *(moje rozhodnutí)*
- **Kdy:** v samostatném vlákně hned po uložení, kódování běží na grafice (NVENC zvládne víc relací naráz, nahrávání to nezastaví). Fronta po jednom clipu.
- **Bezpečnost:** zmenšená verze se zapisuje do `.part` souboru ve stejné složce a pak `os.replace` přes originál. Když se kódování nepovede, **originál zůstane**. Pokud má originál zrovna otevřený přehrávač (Windows ho nedovolí přepsat), zkusí se to znovu několikrát během ~2 minut. Když se to nepovede ani pak, zůstane originál. Clip se nikdy neztratí.
- **Během zmenšování:** „→ Discord“ a „Otevřít“ na tomhle clipu počkají, až zmenšování doběhne (per-clip `threading.Event`). Discord tak rovnou dostane malý soubor a přehrávač nebude držet originál, který se má přepsat.
- **Originál** se přepíše, do koše nejde, jinak by se místo neušetřilo.
- **Náhledy** se klíčují podle velikosti a mtime, takže se samy obnoví.

## Co se nedělá
- Staré clipy uložené před touhle změnou se nepřevádějí. Discord pro ně funguje jako dřív přes cache. Hromadné zmenšení se může doplnit později.
- Nic se neodhaluje „rozbalováním“ při přehrávání.

## Na co si dát pozor
- Clip 60/120 s se do 10 MB vejde jen v 540p/360p (stejně jako dnes na Discordu). Je to důsledek pevného rozpočtu.
- Testy: `media.compact_clip` (nahradí, při chybě nechá originál, opakuje při zamčeném souboru), `config` (`compact`), `core` (Discord čeká na zmenšení) a live test se skutečným ffmpeg.
