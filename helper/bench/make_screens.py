#!/usr/bin/env python3
"""Render realistic fake desktop screens with headless Chrome plus exact ground truth.

    python make_screens.py OUTDIR PHOTODIR

PHOTODIR holds any photos (png/jpg/webp).  For every screen OUTDIR gets
NAME.png and NAME.json with word boxes (JS Range.getClientRects) and the
rectangles of every element marked data-r="photo|thumb|avatar|card|icon|...".
"""
import html, json, os, pathlib, random, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

PL = """Rada Ministrów przyjęła projekt ustawy o ochronie zwierząt domowych.
Wrocławskie lotnisko obsłużyło w listopadzie rekordową liczbę pasażerów.
Naukowcy z Krakowa odkryli nowy gatunek ważki żyjącej w Tatrach.
Zażółć gęślą jaźń, a potem spróbuj jeszcze raz na świeżo.
Średnia cena mieszkań w Łodzi wzrosła o 4,7% w ciągu roku.
Pociągi do Gdańska będą kursować częściej już od poniedziałku.
Świąteczny jarmark na Rynku Głównym potrwa do 2 stycznia.
Śnieżyca sparaliżowała drogi na Podhalu, służby pracują całą noc.
Wydawnictwo ogłosiło wyniki konkursu na najlepszą książkę dla dzieci.
Mieszkańcy skarżą się na hałas dochodzący z pobliskiej budowy.
Ósmy dzień strajku: związkowcy żądają podwyżek i krótszych zmian.
Zespół z Poznania wygrał międzynarodowe zawody robotów kroczących.
Czy sztuczna inteligencja zmieni sposób, w jaki uczymy się języków?
Kąpielisko nad jeziorem Śniardwy zostanie otwarte dopiero w czerwcu.""".splitlines()
EN = """The committee postponed its decision until the end of January.
Researchers measured a small but consistent drop in battery life.
You can restore deleted files within 30 days from the trash folder.
Local bakeries report the busiest week since they opened in 2011.
Nothing beats a quiet morning walk along the frozen river bank.
Version 4.2 fixes a crash when resuming from suspend on some laptops.
The new tram line connects the harbour with the university campus.
Please review the attached invoice and confirm the delivery address.
Critics praised the soundtrack, but found the final act too long.
How to choose a mechanical keyboard without annoying your colleagues
Seven simple recipes that only need one pan and twenty minutes
A practical guide to repairing vintage film cameras at home
Engineers replaced the old bridge bearings during a single weekend.
Click "Save draft" before closing the tab, or your changes are lost.""".splitlines()
ZH = "今天的天气非常好，我们去公园散步吧。 新版本修复了许多已知问题。 请在设置中选择您的语言。 人工智能正在改变世界".split()
JA = "東京の天気は晴れです。 設定を開いて言語を選択してください。 新しいカメラを買いました。 検索結果が見つかりません".split()
RU = """Правительство утвердило новый план развития железных дорог.
Погода в выходные будет солнечной, но холодной.
Нажмите кнопку «Сохранить», чтобы не потерять изменения.
Учёные обнаружили неизвестный вид бабочек в горах.""".splitlines()
UK = ["Київ готується до новорічних свят, ялинку вже встановлено.", "Їжак з'їв яблуко під старою грушею."]
MISC = ["Größe ändern und Übersicht schließen", "¿Dónde está la biblioteca más próxima?", "Ça ne marche plus très bien, hélas",
        "Příliš žluťoučký kůň úpěl ďábelské ódy", "Hızlı kahverengi tilki tembel köpeğin üzerinden atlar", "Tårtan är väldigt god på fredagar"]
NAMES = ["Zofia Wiśniewska", "Łukasz Dąbrowski", "Anna Nowak", "Tom Becker", "Małgorzata Żak", "Ola K.", "Prof. James Lin", "Świat Gier", "Kuchnia u Basi", "DevNotes"]

R = random.Random(7)
def s(lang=None):
    return R.choice(PL if (lang or R.choice(["pl", "en"])) == "pl" else EN)
def para(n, lang=None):
    return " ".join(s(lang) for _ in range(n))
E = html.escape

class Photos:
    def __init__(self, d):
        self.p = sorted(p for p in pathlib.Path(d).iterdir() if p.suffix in (".png", ".jpg", ".webp"))
        self.i = 0
    def __call__(self):
        self.i += 1
        return self.p[(self.i * 7) % len(self.p)].resolve().as_uri()
PH = None
def img(w, h, kind="photo", radius=0, extra=""):
    return f'<img data-r="{kind}" src="{PH()}" style="width:{w};height:{h};object-fit:cover;border-radius:{radius}px;display:block;{extra}">'

def titlebar(t, dark):
    bg, fg = ("#303030", "#fff") if dark else ("#ebebeb", "#2e2e2e")
    return (f'<div style="height:40px;flex:none;background:{bg};color:{fg};display:flex;align-items:center;justify-content:space-between;padding:0 12px;font:700 14px Adwaita Sans">'
            f'<span style="width:60px;font-size:18px">≡</span><span>{E(t)}</span><span style="display:flex;gap:8px">' +
            "".join(f'<svg width=22 height=22><circle cx=11 cy=11 r=11 fill="{fg}" opacity=".12"/><path d="{p}" stroke="{fg}" fill="none" stroke-width="1.6"/></svg>'
                    for p in ("M7 14h8", "M7 7h8v8h-8z", "M7 7l8 8M15 7l-8 8")) + "</span></div>")

def news():
    nav = "".join(f"<span>{x}</span>" for x in ["Najnowsze", "Polska", "Świat", "Biznes", "Kultura", "Sport", "Zdrowie", "Podróże"])
    cards = "".join(f'''<div data-r="card" style="background:#fff;border:1px solid #d8dbe0;border-radius:8px;overflow:hidden">
      {img("100%", "150px", "photo")}<div style="padding:12px"><b style="font-size:16px;line-height:1.3;display:block">{E(s("pl"))}</b>
      <p style="margin:6px 0 8px;color:#444;font-size:13px;line-height:1.5">{E(s("pl"))}</p><span style="font-size:11px;color:#6a6f78">{R.randint(2,59)} min temu · {E(R.choice(NAMES))}</span></div></div>''' for _ in range(6))
    side = "".join(f'''<div style="display:flex;gap:10px;margin-bottom:14px">{img("96px","64px","thumb",4)}<div style="flex:1"><div style="font-size:13px;line-height:1.35;font-weight:600">{E(s())}</div>
      <span style="font-size:11px;color:#777">{R.randint(1,23)} grudnia 2026</span></div></div>''' for _ in range(7))
    return f'''<div style="height:100%;background:#f4f5f7;color:#16181c;font-family:'Adwaita Sans';overflow:hidden">
    <div style="background:#b3141b;color:#fff;padding:10px 24px;display:flex;gap:24px;align-items:center"><b style="font-size:24px">Dziennik Północny</b><div style="display:flex;gap:20px;font-size:14px">{nav}</div></div>
    <div style="display:flex;gap:28px;padding:20px 24px"><div style="flex:2.2"><h1 style="font-size:34px;margin:0 0 10px;line-height:1.15">{E(s("pl"))}</h1>
    <div style="display:flex;gap:20px;margin-bottom:18px">{img("46%","260px","photo")}<div style="flex:1;font-size:15px;line-height:1.55;font-family:'Noto Sans','Adwaita Sans'">{E(para(6,"pl"))}</div></div>
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:18px">{cards}</div></div>
    <div style="flex:1"><h3 style="margin:0 0 12px;font-size:18px">Najczęściej czytane</h3>{side}
    <div data-r="card" style="background:#fff7dc;border:1px solid #ecd98f;border-radius:10px;padding:14px;font-size:14px;line-height:1.5">{E(para(2,"en"))}</div></div></div></div>'''

def video():
    items = "".join(f'''<div><div style="position:relative">{img("100%","auto","thumb",12,"aspect-ratio:16/9")}<span style="position:absolute;right:8px;bottom:8px;background:rgba(0,0,0,.8);color:#fff;font-size:12px;padding:2px 5px;border-radius:4px">{R.randint(1,59)}:{R.randint(10,59)}</span></div>
      <div style="display:flex;gap:12px;margin-top:10px">{img("36px","36px","avatar",18)}<div><div style="font-size:14px;font-weight:600;line-height:1.4">{E(s())}</div><div style="font-size:12px;color:#aaa;margin-top:4px">{E(R.choice(NAMES))}</div><div style="font-size:12px;color:#aaa">{R.randint(2,900)} tys. wyświetleń • {R.randint(2,11)} miesięcy temu</div></div></div></div>''' for _ in range(16))
    left = "".join(f'<div style="padding:9px 12px;border-radius:10px;{"background:#272727" if i==0 else ""}">{t}</div>' for i, t in enumerate(["Główna", "Shorts", "Subskrypcje", "Historia", "Playlisty", "Do obejrzenia", "Polubione filmy", "Na czasie", "Muzyka", "Gry", "Wiadomości", "Sport", "Ustawienia", "Pomoc"]))
    chips = "".join(f'<span style="background:{"#f1f1f1;color:#0f0f0f" if i==0 else "#272727"};border-radius:8px;padding:6px 12px">{t}</span>' for i, t in enumerate(["Wszystko", "Muzyka", "Na żywo", "Gotowanie", "Informatyka", "Przyroda", "Ostatnio przesłane", "Nowe dla Ciebie"]))
    return f'''<div style="height:100%;background:#0f0f0f;color:#f1f1f1;font-family:Roboto,'Adwaita Sans';overflow:hidden">
    <div style="height:56px;display:flex;align-items:center;justify-content:space-between;padding:0 20px"><b style="font-size:20px">▶ Wideo</b><div style="border:1px solid #303030;border-radius:20px;width:36%;padding:9px 16px;color:#888;font-size:15px;background:#121212">Szukaj</div>{img("32px","32px","avatar",16)}</div>
    <div style="display:flex"><div style="width:200px;padding:10px;font-size:14px">{left}</div><div style="flex:1;padding:8px 20px"><div style="display:flex;gap:12px;font-size:14px;margin-bottom:18px">{chips}</div>
    <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:28px 16px">{items}</div></div></div></div>'''

def term(size=14, dark=True):
    L = ['<span style="color:#57e389">saint@fedora</span>:<span style="color:#62a0ea">~/Projekty/zażółć</span>$ ls -la --color=auto']
    for n in ["README.md", "Makefile", "src", "żółw.txt", "docker-compose.yml", "pyproject.toml", ".gitignore", "node_modules", "wyniki_2026-12-24.csv", "build.sh"]:
        L.append(f"-rw-r--r--. 1 saint saint {R.randint(100,99999):>7} Dec {R.randint(1,24):>2} {R.randint(10,23)}:{R.randint(10,59)} {n}")
    L.append('<span style="color:#57e389">saint@fedora</span>:<span style="color:#62a0ea">~/Projekty/zażółć</span>$ git log --oneline --decorate -n 12')
    for _ in range(12):
        L.append(f'<span style="color:#f8e45c">{R.getrandbits(28):07x}</span> {E(R.choice(["fix","feat","docs","chore"]))}: {E(s("en")).lower()}')
    L.append('<span style="color:#57e389">saint@fedora</span>:<span style="color:#62a0ea">~/Projekty/zażółć</span>$ ping -c 8 example.org')
    for i in range(8):
        L.append(f"64 bytes from 93.184.216.34 (93.184.216.34): icmp_seq={i+1} ttl=5{i} time={R.uniform(9,99):.1f} ms")
    L.append('<span style="color:#ed333b">error[E0382]</span>: borrow of moved value: `config`')
    L += ["  --> src/main.rs:42:17", "   |", "40 |     let app = App::new(config);", "   |                        ------ value moved here", "42 |     println!(\"{:?}\", config);", "   |                      ^^^^^^ value borrowed here after move"]
    bg, fg = ("#1d1d20", "#ffffff") if dark else ("#ffffff", "#1d1d20")
    return f'<div style="height:100%;display:flex;flex-direction:column">{titlebar("saint@fedora: ~/Projekty/zażółć", dark)}<pre style="margin:0;flex:1;overflow:hidden;background:{bg};color:{fg};font:{size}px/1.3 Adwaita Mono;padding:8px 10px">' + "\n".join(L) + "</pre></div>"

def code():
    src = pathlib.Path(json.__file__).with_name("decoder.py").read_text().splitlines()[60:140]
    out = []
    for i, l in enumerate(src):
        t = E(l)
        t = re.sub(r"\b(def|return|if|else|elif|for|while|try|except|raise|import|from|not|in|is|None|True|False|class|continue|break|pass|and|or)\b", r'<span style="color:#ff7b72">\1</span>', t)
        out.append(f'<span style="color:#6e7681">{i+61:>4}</span>  {t}')
    tree = "".join(f'<div style="padding:3px 0 3px {10+14*d}px">{n}</div>' for d, n in [(0, "▾ circle-search"), (1, "▾ helper"), (2, "decoder.py"), (2, "encoder.py"), (2, "scanner.py"), (1, "▸ tests"), (1, "LICENSE"), (1, "README.md"), (1, "package.json")])
    return f'''<div style="height:100%;display:flex;flex-direction:column;background:#0d1117;color:#e6edf3;font:13px 'Adwaita Sans'"><div style="height:34px;background:#010409;display:flex;gap:22px;align-items:center;padding:0 14px">{"".join(f"<span>{x}</span>" for x in ["File","Edit","Selection","View","Go","Run","Terminal","Help"])}</div>
    <div style="flex:1;display:flex;min-height:0"><div style="width:230px;border-right:1px solid #30363d;padding-top:8px">{tree}</div><pre style="margin:0;padding:8px;font:14px/1.45 Adwaita Mono;overflow:hidden;flex:1">{chr(10).join(out)}</pre></div><div style="height:24px;background:#1f6feb;font-size:12px;display:flex;gap:16px;align-items:center;padding:0 10px"><span>main*</span><span>Ln 84, Col 17</span><span>Spaces: 4</span><span>UTF-8</span><span>Python 3.15.3</span></div></div>'''

def settings():
    side = ["Sieć", "Bluetooth", "Ekrany", "Dźwięk", "Zasilanie", "Wielozadaniowość", "Wygląd", "Aplikacje", "Powiadomienia", "Wyszukiwanie", "Konta online", "Udostępnianie", "Mysz i panel dotykowy", "Klawiatura", "Drukarki", "Ułatwienia dostępu", "Prywatność i bezpieczeństwo"]
    sb = "".join(f'<div style="display:flex;gap:12px;align-items:center;padding:9px 12px;border-radius:6px;{"background:#d9d9d9" if i==6 else ""}"><svg width=16 height=16><rect x=1 y=1 width=14 height=14 rx=4 fill="none" stroke="#333" stroke-width=1.6 /><circle cx=8 cy=8 r=3 fill="#333"/></svg>{t}</div>' for i, t in enumerate(side))
    def group(title, rows):
        rr = "".join(f'<div style="display:flex;justify-content:space-between;align-items:center;padding:10px 14px;{"border-top:1px solid #e4e4e4" if i else ""}"><div><div>{E(a)}</div><div style="font-size:12px;color:#6b6b6b;margin-top:2px">{E(b)}</div></div>{c}</div>' for i, (a, b, c) in enumerate(rows))
        return f'<h4 style="margin:22px 0 8px;font-size:14px">{title}</h4><div data-r="card" style="background:#fff;border-radius:12px;box-shadow:0 0 0 1px rgba(0,0,0,.05),0 1px 3px rgba(0,0,0,.12)">{rr}</div>'
    sw = lambda on: f'<div style="width:44px;height:24px;border-radius:12px;background:{"#3584e4" if on else "#c9c9c9"};position:relative"><div style="position:absolute;top:2px;{"right" if on else "left"}:2px;width:20px;height:20px;border-radius:10px;background:#fff"></div></div>'
    walls = "".join(img("180px", "112px", "thumb", 10) for _ in range(6))
    return f'''<div style="height:100%;display:flex;flex-direction:column;background:#fafafa;color:#2e2e2e;font:15px 'Adwaita Sans'">{titlebar("Ustawienia", False)}<div style="flex:1;display:flex;min-height:0"><div style="width:270px;background:#ebebeb;padding:8px;font-size:14px">{sb}</div>
    <div style="flex:1;padding:6px 40px;overflow:hidden">{group("Styl", [("Tryb ciemny","Używaj ciemnych kolorów w aplikacjach",sw(False)),("Kolor akcentu","Niebieski",""),("Zmniejsz animacje","Wyłącza przejścia i efekty powłoki",sw(True))])}
    <h4 style="margin:22px 0 8px;font-size:14px">Tło</h4><div style="display:flex;flex-wrap:wrap;gap:14px">{walls}</div>{group("Tekst", [("Duży tekst","Zwiększa rozmiar tekstu interfejsu",sw(False)),("Czcionka interfejsu","Adwaita Sans 11",""),("Czcionka dokumentów","Adwaita Sans 12",""),("Czcionka o stałej szerokości","Adwaita Mono 11","")])}</div></div></div>'''

def chat(qr):
    def msg(me, t, extra=""):
        return f'<div style="display:flex;gap:10px;margin:10px 0;{"flex-direction:row-reverse" if me else ""}">{img("40px","40px","avatar",20)}<div style="max-width:62%;background:{"#2b5278" if me else "#182533"};border-radius:12px;padding:8px 12px;font-size:14px;line-height:1.45">{extra}{E(t)}<span style="font-size:11px;color:#8aa3b8;margin-left:10px">{R.randint(10,23)}:{R.randint(10,59)}</span></div></div>'
    lst = "".join(f'<div style="display:flex;gap:10px;padding:9px 10px;{"background:#2b5278" if i==1 else ""}">{img("46px","46px","avatar",23)}<div style="min-width:0"><b style="font-size:14px">{E(n)}</b><div style="font-size:13px;color:#8aa3b8;margin-top:3px">{E(" ".join(s().split()[:4]))}…</div></div></div>' for i, n in enumerate(NAMES))
    return f'''<div style="height:100%;display:flex;background:#0e1621;color:#f5f5f5;font-family:'Noto Sans','Adwaita Sans'"><div style="width:290px;background:#17212b">{lst}</div><div style="flex:1;padding:10px 22px;overflow:hidden">{msg(0,s("pl"))}{msg(1,s("pl"))}{msg(0,s("en"),img("300px","200px","photo",8,"margin-bottom:6px"))}{msg(1,"Zeskanuj kod, żeby dołączyć do sieci",f'<img data-r="qr" src="{qr}" style="width:170px;height:170px;display:block;margin-bottom:6px">')}{msg(0,para(3,"pl"))}{msg(1,s("en"))}{msg(0,s("pl"))}</div></div>'''

def hero():
    return f'''<div style="height:100%;position:relative;color:#fff;font-family:Cantarell,'Adwaita Sans'"><img src="{PH.hero}" style="position:absolute;width:100%;height:100%;object-fit:cover"><div style="position:absolute;inset:0;background:rgba(0,0,0,.28)"></div>
    <div style="position:absolute;left:7%;top:18%;width:60%"><h1 style="font-size:88px;line-height:1.05;margin:0">Odkryj dziką Północ</h1><p style="font-size:24px;line-height:1.4">{E(s("pl"))} {E(s("en"))}</p><span style="display:inline-block;background:#fff;color:#111;border-radius:30px;padding:14px 30px;font-size:18px;font-weight:700">Zarezerwuj teraz</span></div>
    <div style="position:absolute;left:7%;top:5%;right:7%;display:flex;justify-content:space-between;font-size:16px"><b>NordTravel</b><span>Kierunki&nbsp;&nbsp;&nbsp;&nbsp;Oferty&nbsp;&nbsp;&nbsp;&nbsp;Kontakt</span></div>
    <div style="position:absolute;left:7%;right:7%;bottom:6%;display:flex;gap:20px">{"".join(f'<div data-r="card" style="flex:1;background:rgba(20,20,25,.86);border-radius:14px;padding:18px;font-size:14px;line-height:1.5"><b style="font-size:20px;display:block;margin-bottom:6px">{t}</b>{E(s("pl"))} <span style="color:#ffd166">od {R.randint(400,2900)} zł</span></div>' for t in ["Islandia","Norwegia","Laponia"])}</div></div>'''

def table():
    head = ["Lp.", "Nazwa produktu", "Ilość", "Cena netto", "VAT", "Wartość", "Uwagi"]
    items = ["Śruba M8×40 ocynk", "Łożysko 6204-2RS", "Panel fotowoltaiczny 450 W", "Falownik trójfazowy", "Kabel solarny 6 mm²", "Złącze MC4 (para)", "Rozdzielnica natynkowa", "Wyłącznik różnicowoprądowy", "Uchwyt dachowy", "Szyna montażowa 3,3 m"]
    rows = "".join("<tr>" + "".join(f'<td style="border:1px solid #d0d4da;padding:4px 8px;{"text-align:right" if k in (0,2,3,4,5) else ""}">{E(c)}</td>' for k, c in enumerate([str(i + 1), items[i % 10], str(R.randint(1, 400)), f"{R.uniform(2,3000):.2f}".replace(".", ","), "23%", f"{R.uniform(100,90000):.2f} zł".replace(".", ","), " ".join(s().split()[:4])])) + "</tr>" for i in range(34))
    return f'''<div style="height:100%;background:#fff;color:#222;font:13px 'Adwaita Sans';overflow:hidden">{titlebar("Zestawienie_grudzień.ods — LibreOffice Calc", False)}<div style="padding:6px 10px;background:#f5f5f5;border-bottom:1px solid #ccc;display:flex;gap:18px">{"".join(f"<span>{x}</span>" for x in ["Plik","Edycja","Widok","Wstaw","Format","Arkusz","Dane","Narzędzia","Okno","Pomoc"])}</div>
    <table style="border-collapse:collapse;margin:10px;font-size:12px"><tr>{"".join(f'<th style="border:1px solid #b9bfc7;background:#e9edf2;padding:5px 8px">{h}</th>' for h in head)}</tr>{rows}</table></div>'''

def shop():
    c = "".join(f'''<div data-r="card" style="background:#fff;border-radius:4px;box-shadow:0 1px 4px rgba(0,0,0,.18);padding:14px"><div style="height:170px">{img("100%","170px","photo")}</div><div style="font-size:14px;line-height:1.4;margin-top:10px">{E(s())}</div><div style="font-size:20px;font-weight:700;margin-top:6px">{R.randint(19,2999)},{R.randint(10,99)} zł</div><div style="font-size:12px;color:#0a7d32">darmowa dostawa jutro</div>
    <div style="margin-top:8px;background:#ff5a00;color:#fff;text-align:center;border-radius:3px;padding:8px;font-size:13px;font-weight:600">DODAJ DO KOSZYKA</div></div>''' for _ in range(12))
    f = "".join(f'<div style="margin:7px 0"><span style="display:inline-block;width:13px;height:13px;border:1px solid #888;border-radius:2px;margin-right:8px;vertical-align:-2px"></span>{t}</div>' for t in ["Nowe", "Używane", "Odnowione", "Darmowa dostawa", "Odbiór w punkcie", "Smart!", "Kup teraz", "Licytacja"])
    return f'''<div style="height:100%;background:#eceff1;color:#222;font-family:'Open Sans','Adwaita Sans';overflow:hidden"><div style="background:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center"><b style="font-size:26px;color:#ff5a00">sklepik</b><div style="flex:1;border:1px solid #767676;padding:9px 12px;font-size:14px;color:#767676">czego szukasz?</div><span style="font-size:14px">Moje konto</span></div>
    <div style="display:flex;gap:20px;padding:18px 24px"><div style="width:200px;font-size:14px"><b>Filtry</b>{f}</div><div style="flex:1;display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:16px">{c}</div></div></div>'''

def files():
    names = ["Dokumenty", "Pobrane", "Zdjęcia", "Muzyka", "Wideo", "faktura_12.pdf", "umowa najmu.odt", "Zrzut ekranu.png", "budżet.ods", "prezentacja.odp", "kopia zapasowa", "notatki.txt"]
    icons = [p for p in pathlib.Path("/usr/share/icons/hicolor/scalable/apps").glob("org.gnome.*.svg") if "symbolic" not in p.name and "Devel" not in p.name]
    icons.sort()
    g = "".join(f'<div style="width:130px;text-align:center"><img data-r="icon" src="{icons[i % len(icons)].as_uri()}" style="width:72px;height:72px"><div style="font-size:13px;margin-top:6px">{n}</div></div>' for i, n in enumerate(names * 2))
    return f'''<div style="height:100%;display:flex;flex-direction:column;background:#242424;color:#fff;font:14px 'Adwaita Sans'">{titlebar("Katalog domowy", True)}<div style="flex:1;display:flex;min-height:0"><div style="width:200px;background:#2e2e32;padding:10px;font-size:14px;line-height:2.4">{"<br>".join(["Ostatnie","Oznaczone","Katalog domowy","Dokumenty","Pobrane","Kosz"])}</div><div style="flex:1;display:flex;flex-wrap:wrap;gap:26px 16px;padding:24px;align-content:flex-start;overflow:hidden">{g}</div></div></div>'''

def world():
    b = lambda t, l, f="'Adwaita Sans','Noto Sans CJK SC'": f'<div style="background:#fff;border:1px solid #ddd;border-radius:8px;padding:14px"><h2 style="margin:0 0 8px;font-size:22px">{t}</h2>' + "".join(f'<p style="margin:6px 0;font:{z}px/1.5 {f}">{E(x)}</p>' for x in l for z in (14, 16)) + "</div>"
    return f'''<div style="height:100%;background:#f0f1f4;color:#1b1b1b;font-family:'Adwaita Sans','Noto Sans CJK SC';padding:20px;box-sizing:border-box;display:grid;grid-template-columns:1fr 1fr;gap:18px;align-content:start;overflow:hidden">{b("中文新闻",ZH)}{b("日本語",JA,"'Noto Sans CJK JP'")}{b("Новости",RU)}{b("Новини",UK)}{b("Europa",MISC)}</div>'''

def dash():
    tiles = "".join(f'<div data-r="card" style="background:#1e2030;border-radius:14px;padding:16px"><div style="font-size:12px;color:#9aa0b8">{t}</div><div style="font-size:30px;font-weight:700;margin-top:6px">{v}</div><div style="font-size:12px;color:#5ad19a;margin-top:4px">+{R.randint(1,20)}% od wczoraj</div></div>' for t, v in [("Produkcja dzisiaj", "18,4 kWh"), ("Zużycie", "9,7 kWh"), ("Bateria", "82%"), ("Oszczędność CO₂", "11 kg")])
    pts = " ".join(f"{i*20},{150-abs((i%24)-12)*-8-R.randint(0,30)-60}" for i in range(48))
    return f'''<div style="height:100%;background:#161722;color:#eef;font-family:'Adwaita Sans';padding:18px;box-sizing:border-box;overflow:hidden"><h2 style="margin:0 0 14px;font-size:22px">Panel instalacji</h2><div style="display:grid;grid-template-columns:repeat(4,1fr);gap:14px">{tiles}</div>
    <div data-r="card" style="background:#1e2030;border-radius:14px;margin-top:14px;padding:16px"><div style="font-size:14px;margin-bottom:8px">Moc chwilowa (ostatnie 24 godziny)</div><svg viewBox="0 0 940 200" style="width:100%;height:220px" preserveAspectRatio="none"><polyline points="{pts}" fill="none" stroke="#ffb454" stroke-width="3"/></svg></div>
    <div style="display:flex;gap:14px;margin-top:14px">{img("50%","240px","photo",14)}<div data-r="card" style="flex:1;background:#1e2030;border-radius:14px;padding:16px;font-size:13px;line-height:1.6">{E(para(4,"pl"))}</div></div></div>'''

def on_backdrop(css, objects):
    """Gradients and blurs, plain (nothing may be found) or with real things on them."""
    o = ""
    if objects:
        o = "".join(f'<div style="position:absolute;left:{120 + i * 330}px;top:150px">{img("280px", "180px", "photo", r)}</div>' for i, r in enumerate((0, 0, 12, 12)))
        o += "".join(f'<div style="position:absolute;left:{120 + i * 120}px;top:400px">{img("72px", "72px", "avatar", 36)}</div>' for i in range(4))
        o += "".join(f'<div data-r="card" style="position:absolute;left:{120 + i * 460}px;top:560px;width:400px;height:170px;background:{c};border-radius:12px;padding:16px;box-sizing:border-box;font:14px/1.5 Adwaita Sans;color:{f}">{E(para(2, "pl"))}</div>' for i, (c, f) in enumerate((("#fff", "#222"), ("#242424", "#eee"), ("rgba(20,20,25,.86)", "#eee"))))
    return f'<div style="position:relative;height:100%;overflow:hidden"><div style="position:absolute;inset:{"-60px" if "blur" in css else "0"};{css}"></div>{o}</div>'

def screen(*wins):
    """Windows side by side: (html, width fraction)."""
    if len(wins) == 1:
        body = f'<div style="position:absolute;inset:32px 0 0 0;overflow:hidden">{wins[0][0]}</div>'
    else:
        x, body = 0.8, ""
        for h, f in wins:
            w = f * 100 - 0.8 * (1 + 1 / len(wins))
            body += f'<div data-r="window" style="position:absolute;top:48px;bottom:16px;left:{x}%;width:{w}%;border-radius:12px;overflow:hidden;box-shadow:0 4px 18px rgba(0,0,0,.5)">{h}</div>'
            x += w + 0.8
    bar = '<div style="position:absolute;left:0;right:0;top:0;height:32px;background:#000;color:#fff;font:700 13px Adwaita Sans;display:flex;justify-content:space-between;align-items:center;padding:0 14px"><span>Podgląd</span><span>czw. 24 gru 19:42</span><span>pl&nbsp;&nbsp;&nbsp;86%</span></div>'
    return f'<!doctype html><meta charset=utf-8><style>*{{scrollbar-width:none}}body{{margin:0;width:@W@px;height:@H@px;background:url({PH.wall}) center/cover #345;position:relative;overflow:hidden}}</style><body>{bar}{body}'

JS = r"""<script>window.addEventListener('load',()=>{document.fonts.ready.then(()=>{
const W=@W@,H=@H@,out={w:W,h:H,dpr:devicePixelRatio,words:[],regions:[]};
const clip=(el,r)=>{let b={l:Math.max(0,r.left),t:Math.max(0,r.top),r:Math.min(W,r.right),b:Math.min(H,r.bottom)};for(let e=el;e&&e!==document.body;e=e.parentElement){const s=getComputedStyle(e);if(s.overflow!=='visible'&&e.tagName!=='IMG'){const c=e.getBoundingClientRect();b.l=Math.max(b.l,c.left);b.t=Math.max(b.t,c.top);b.r=Math.min(b.r,c.right);b.b=Math.min(b.b,c.bottom);}}return b;};
const tw=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;
const cjk=/[\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]/;
while(n=tw.nextNode()){const p=n.parentElement;if(!p||['SCRIPT','STYLE'].includes(p.tagName))continue;const re=/[^\s\u00a0]+/g;let m;while(m=re.exec(n.data)){const g=document.createRange();g.setStart(n,m.index);g.setEnd(n,m.index+m[0].length);
for(const r of g.getClientRects()){if(r.width<1)continue;const c=clip(p,r);const vis=(c.r-c.l)*(c.b-c.t)/(r.width*r.height);if(!(c.r>c.l&&c.b>c.t)||vis<0.35)continue;out.words.push({t:m[0],b:[r.left,r.top,r.width,r.height],vis:vis,fs:parseFloat(getComputedStyle(p).fontSize),cjk:cjk.test(m[0]),n:g.getClientRects().length});}}}
for(const e of document.querySelectorAll('[data-r]')){const r=e.getBoundingClientRect(),c=clip(e.parentElement,r);if(c.r-c.l<8||c.b-c.t<8)continue;out.regions.push({k:e.dataset.r,b:[c.l,c.t,c.r-c.l,c.b-c.t],full:(c.r-c.l)*(c.b-c.t)>0.98*r.width*r.height});}
const d=document.createElement('script');d.type='application/json';d.id='gt';d.textContent=JSON.stringify(out).replace(/</g,'\\u003c');document.head.appendChild(d);});});</script>"""

def render(name, doc, w, h, dpr, out):
    page = out / f"{name}.html"
    page.write_text((doc + JS).replace("@W@", str(w)).replace("@H@", str(h)))
    DOM = ["--dump-dom"]  # its viewport is 87 px shorter than the window
    base = lambda extra: ["google-chrome", "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--password-store=basic", "--allow-file-access-from-files",
            f"--window-size={w},{h + 87 * (extra is DOM)}", f"--force-device-scale-factor={dpr}", "--virtual-time-budget=4000", "--lang=pl"]
    for extra in ([f"--screenshot={out / (name + '.png')}"], DOM):
        with tempfile.TemporaryDirectory() as prof:
            r = subprocess.run(base(extra) + [f"--user-data-dir={prof}"] + extra + [page.as_uri()], capture_output=True, text=True, timeout=90)
    gt = json.loads(re.search(r'id="gt"[^>]*>(.*?)</script>', r.stdout, re.S).group(1))
    for x in gt["words"] + gt["regions"]:
        x["b"] = [v * dpr for v in x["b"]]
    (out / f"{name}.json").write_text(json.dumps(gt, ensure_ascii=False))
    print(name, gt["w"], gt["h"], len(gt["words"]), "words", len(gt["regions"]), "regions", flush=True)

def main():
    global PH
    out = pathlib.Path(sys.argv[1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    PH = Photos(sys.argv[2])
    walls = [p.resolve().as_uri() for p in PH.p]
    PH.wall = next((u for u in walls if "montclair_dark" in u), walls[0])
    PH.hero = next((u for u in walls if "futurecity_light" in u), walls[-1])
    import segno
    qr = out / "qr.png"
    segno.make("https://example.org/zażółć?id=42", error="m").save(str(qr), scale=6, border=3)
    q = qr.resolve().as_uri()
    S = [("news", screen((news(), 1)), 1920, 1200, 1), ("video", screen((video(), 1)), 1920, 1200, 1), ("term_settings", screen((term(), .5), (settings(), .5)), 1920, 1200, 1),
         ("code", screen((code(), 1)), 1920, 1200, 1), ("chat_table", screen((chat(q), .52), (table(), .48)), 1920, 1200, 1), ("hero", screen((hero(), 1)), 1920, 1200, 1),
         ("shop", screen((shop(), 1)), 1920, 1200, 1), ("world_files", screen((world(), .55), (files(), .45)), 1920, 1200, 1), ("dash_term", screen((dash(), .55), (term(13, False), .45)), 1920, 1200, 1),
         ("uw_news_code_chat", screen((news(), .42), (code(), .28), (chat(q), .3)), 3440, 1440, 1), ("uw_shop_term_table", screen((shop(), .4), (term(12), .25), (table(), .35)), 3440, 1440, 1), ("uw_video", screen((video(), 1)), 3440, 1440, 1),
         ("hidpi_news", screen((news(), 1)), 1280, 800, 1.5)]
    linear, radial = "background:linear-gradient(135deg,#e66100,#813d9c 45%,#1c71d8)", "background:radial-gradient(circle at 40% 45%,#f9f06b,#c64600 40%,#241f31)"
    blur = f"background:url({PH.hero}) center/cover;filter:blur(40px)"
    for n, css in (("linear", linear), ("radial", radial), ("blur", blur)):
        S += [(f"plain_{n}", screen((on_backdrop(css, False), 1)), 1920, 1200, 1), (f"objects_{n}", screen((on_backdrop(css, True), 1)), 1920, 1200, 1)]
    S = [x for x in S if len(sys.argv) < 4 or sys.argv[3] in x[0]]         # optional name filter
    with ThreadPoolExecutor(1) as ex:  # one Chrome at a time
        list(ex.map(lambda a: render(*a, out), S))

if __name__ == "__main__":
    main()
