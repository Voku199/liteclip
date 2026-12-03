"""Download Fraunces (italic) and Space Mono from Google Fonts into web/fonts
and write web/fonts/fonts.css, so the window works offline. Run once:
    python tools/fetch_fonts.py
Both fonts are SIL Open Font License."""
import os
import re
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "web", "fonts")
CSS_URL = ("https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@1,9..144,400..600"
           "&family=Space+Mono:wght@400;700&display=swap")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
KEEP = ("latin", "latin-ext")          # Czech needs latin-ext


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30).read()


def main():
    os.makedirs(OUT, exist_ok=True)
    css = get(CSS_URL).decode()
    blocks = re.findall(r"/\* ([\w-]+) \*/\s*(@font-face \{.*?\})", css, re.S)
    out = []
    for subset, block in blocks:
        if subset not in KEEP:
            continue
        family = re.search(r"font-family: '([^']+)'", block).group(1).replace(" ", "")
        weight = re.search(r"font-weight: ([\d ]+);", block).group(1).replace(" ", "-")
        style = re.search(r"font-style: (\w+);", block).group(1)
        url = re.search(r"url\((https://[^)]+)\)", block).group(1)
        name = f"{family}-{style}-{weight}-{subset}.woff2"
        with open(os.path.join(OUT, name), "wb") as f:
            f.write(get(url))
        out.append(f"/* {subset} */\n" + block.replace(url, name))
        print("saved", name)
    with open(os.path.join(OUT, "fonts.css"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
