#!/usr/bin/env python3
"""Rebuild fixtures/page.{png,json} (needs google-chrome, segno and a photo).  python make_fixture.py PHOTO"""
import pathlib, sys, tempfile
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench"))
import segno
import make_screens as m
with tempfile.TemporaryDirectory() as t:
    t = pathlib.Path(t)
    segno.make("https://example.org/zażółć?id=42", error="m").save(str(t / "qr.png"), scale=4, border=3)
    photo = pathlib.Path(sys.argv[1]).resolve().as_uri()
    doc = f'''<!doctype html><meta charset=utf-8><body style="margin:0;width:@W@px;height:@H@px;background:#f4f5f7;color:#16181c;font:14px/1.5 'Adwaita Sans',Inter,sans-serif;overflow:hidden;position:relative">
<h1 style="position:absolute;left:24px;top:10px;margin:0;font-size:26px">Zażółć gęślą jaźń</h1>
<p style="position:absolute;left:24px;top:64px;width:270px;margin:0">Śnieżyca sparaliżowała drogi na Podhalu, służby pracują całą noc. Pociągi do Łodzi wróciły na trasę.</p>
<p style="position:absolute;left:340px;top:64px;width:270px;margin:0">You can restore deleted files within 30 days from the trash folder. Nothing beats a quiet morning walk.</p>
<img data-r="photo" src="{photo}" style="position:absolute;left:24px;top:170px;width:260px;height:150px;object-fit:cover">
<div data-r="card" style="position:absolute;left:310px;top:170px;width:150px;height:148px;background:#fff;border:1px solid #d0d4da;border-radius:8px"><span style="position:absolute;left:12px;top:10px">Cena: 129,99 zł</span></div>
<img data-r="qr" src="{(t / 'qr.png').as_uri()}" style="position:absolute;left:480px;top:180px;width:140px;height:140px">'''
    m.render("page", doc, 640, 340, 1, t)
    for e in ("png", "json"):
        (HERE / "fixtures" / f"page.{e}").write_bytes((t / f"page.{e}").read_bytes())
