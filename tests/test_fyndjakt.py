"""Tester som körs helt offline: python -m pytest tests"""
import calendar
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

import bedomning
import main
import notis
from databas import Databas
from sources import auctionet, tradera

FRAMTID = int(time.time()) + 86400

AUCTIONET_POST = {
    "id": 5420356, "currency": "SEK", "estimate": 2000, "state": "published",
    "title": 'BOKHYLLA, teak, "Varia bokhylla", AB Möbelfabriken Varia, Flen, 1950/60-tal.',
    "description": "<p>Bokhylla i teak med skåpsdel.\n<br />Höjd ca 210 cm, bredd ca 100 cm.</p>",
    "condition": "<p>Bruksslitage. Stötmärken, repor.</p>",
    "ends_at": FRAMTID, "location": "Norrtälje", "house": "Roslagens Auktionsverk",
    "url": "https://auctionet.com/en/5420356-bookcase-teak",
    "images": [{"w640": "https://images.auctionet.com/thumbs/w640_item_5420356_a.png", "hd": "x"}],
    "bids": [],
}


def test_auctionet_tolkning():
    a = auctionet.tolka(AUCTIONET_POST, "Möbler")
    assert a.nyckel == "auctionet:5420356"
    assert a.pris == 2000 and a.pris_text == "Utrop 2000 SEK"
    assert "<" not in a.beskrivning and "Skick: Bruksslitage" in a.beskrivning
    assert a.url.startswith("https://auctionet.com/sv/")
    assert a.plats == "Roslagens Auktionsverk, Norrtälje"
    assert a.bilder == ["https://images.auctionet.com/thumbs/w640_item_5420356_a.png"]


def test_auctionet_bud_och_avslutade():
    post = dict(AUCTIONET_POST, bids=[{"amount": 1500}, {"amount": 2600}])
    assert auctionet.tolka(post).pris == 2600
    assert auctionet.tolka(dict(AUCTIONET_POST, ends_at=1)) is None
    assert auctionet.tolka(dict(AUCTIONET_POST, state="ended")) is None


def test_tradera_tolkning_camel_och_pascal():
    camel = {"id": 123, "shortDescription": "Jordglob 1930-tal", "buyItNowPrice": 900,
             "thumbnailLink": "https://img/t.jpg", "itemLink": "https://www.tradera.com/item/1/123/x",
             "endDate": "2026-10-10T18:00:00Z"}
    a = tradera.tolka(camel, "Konst och dekor")
    assert a.titel == "Jordglob 1930-tal" and a.pris == 900 and a.bilder == ["https://img/t.jpg"]
    pascal = {"Id": 5, "ShortDescription": "Karta", "MaxBid": 300, "BuyItNowPrice": 800, "HasBids": True,
              "ImageLinks": ["https://img/1.jpg"]}
    b = tradera.tolka(pascal)
    assert b.pris == 300 and "köp nu 800" in b.pris_text and b.url.endswith("/item/5")
    assert tradera._poster({"items": [camel]}) == [camel]


def test_forfilter():
    cfg = {"uteslut_ord": ["ikea"], "max_pris": 1000}
    a = auctionet.tolka(AUCTIONET_POST)
    assert "pris" in main.forfiltrera(a, cfg)
    a.pris = 500
    assert main.forfiltrera(a, cfg) is None
    a.titel += " IKEA"
    assert "ikea" in main.forfiltrera(a, cfg)


def test_tolka_ai_svar():
    assert bedomning.tolka_svar('{"betyg": 8, "motivering": "Mörk valnöt.", "jamforsok": "bokskåp valnöt"}') == (8, "Mörk valnöt.", "bokskåp valnöt")
    assert bedomning.tolka_svar('{"betyg": 8, "motivering": "x"}') == (8, "x", "")
    assert bedomning.tolka_svar('Här: {"betyg": "9", "motivering": "x"}')[0] == 9
    assert bedomning.tolka_svar("nonsens")[0] == 0


def test_bedom_skickar_bilder_och_stil():
    anrop = {}

    class Falsk:
        class messages:
            @staticmethod
            def create(**kw):
                anrop.update(kw)
                return SimpleNamespace(content=[SimpleNamespace(text='{"betyg":7,"motivering":"ok","jamforsok":"teak bokhylla"}')])

    a = auctionet.tolka(AUCTIONET_POST)
    assert bedomning.bedom(a, "MIN STIL", "modell-x", Falsk) == (7, "ok", "teak bokhylla")
    assert "MIN STIL" in anrop["system"]
    delar = anrop["messages"][0]["content"]
    assert delar[0]["type"] == "image" and delar[0]["source"]["type"] == "url"


def test_notistext_escapar_html():
    a = auctionet.tolka(dict(AUCTIONET_POST, title="Lampa <mässing> & glas"))
    t = notis.formatera(a, 8, "Passar <bra>")
    assert "&lt;mässing&gt; &amp;" in t and "&lt;bra&gt;" in t and "8/10" in t


def test_databas_och_traffar(tmp_path):
    db = Databas(tmp_path / "t.db")
    bra = auctionet.tolka(AUCTIONET_POST, "Möbler")
    dalig = auctionet.tolka(dict(AUCTIONET_POST, id=2), "Möbler")
    gammal = auctionet.tolka(dict(AUCTIONET_POST, id=3), "Möbler")
    gammal.slutar_ts = 1
    assert not db.finns(bra.nyckel)
    db.spara(bra, 8, "m", True)
    db.spara(dalig, 3, "nej")
    db.spara(gammal, 9, "utgången")
    assert db.finns(bra.nyckel)
    t = db.traffar(6)
    assert [r["nyckel"] for r in t] == [bra.nyckel]
    assert t[0]["bilder"] == bra.bilder and t[0]["kategori"] == "Möbler"
    assert db.rensa_gamla() == {"tomda": 1, "borttagna": 0}   # den utgångna töms på bilder och länk men finns kvar
    assert db.finns(bra.nyckel) and db.finns(gammal.nyckel)
    rad = db.con.execute("SELECT bilder, url, motivering FROM sedda WHERE nyckel = ?", (gammal.nyckel,)).fetchone()
    assert rad["bilder"] is None and rad["url"] is None and rad["motivering"] == "utgången"
    assert db.traffar(6)[0]["bilder"] == bra.bilder   # den aktiva rörs inte
    # Rader äldre än 60 dagar försvinner helt – men inte annonser som fortfarande pågår.
    db.con.execute("UPDATE sedda SET sedd = datetime('now', '-70 days') WHERE nyckel IN (?, ?)", (gammal.nyckel, bra.nyckel))
    db.con.commit()
    assert db.rensa_gamla() == {"tomda": 0, "borttagna": 1}
    assert db.finns(bra.nyckel) and not db.finns(gammal.nyckel)


def test_gammal_databas_migreras(tmp_path):
    import sqlite3
    f = tmp_path / "old.db"
    con = sqlite3.connect(f)
    con.execute("CREATE TABLE sedda (nyckel TEXT PRIMARY KEY, titel TEXT, url TEXT, betyg INTEGER, motivering TEXT, notifierad INTEGER DEFAULT 0, sedd TEXT DEFAULT CURRENT_TIMESTAMP)")
    con.execute("INSERT INTO sedda (nyckel, titel, url, betyg, motivering) VALUES ('x:1','t','u',8,'m')")
    con.commit(); con.close()
    db = Databas(f)
    assert db.finns("x:1") and db.traffar(6)[0]["bilder"] == []


def test_sajt_byggs(tmp_path, monkeypatch):
    import sajt, json
    monkeypatch.setattr(sajt, "UT", tmp_path)
    db = Databas(tmp_path / "t.db")
    db.spara(auctionet.tolka(dict(AUCTIONET_POST, title="Lampa </script><b>"), "Belysning"), 9, "Mässing")
    cfg = {"min_betyg": 7, "_admins": {"per"}, "spar": {"hemmet": {"namn": "H", "sokningar": {"Belysning": []}}}}
    db.con.execute("UPDATE sedda SET spar='hemmet'"); db.con.commit()
    fil = sajt.bygg(db, cfg)
    assert fil == tmp_path / "data" / "fynd.json"
    data = json.loads(fil.read_text(encoding="utf-8"))
    assert data["poster"] == [] and data["spar"] == [] and data["uppdaterad"]  # inga fynd i den publika filen
    assert sajt.anvandarfynd(db, cfg)["per"]["poster"][0]["motivering"] == "Mässing"
    # Spår med publik: true får sina fynd i filen.
    cfg["spar"]["hemmet"]["publik"] = True
    data = json.loads(sajt.bygg(db, cfg).read_text(encoding="utf-8"))
    assert [p["motivering"] for p in data["poster"]] == ["Mässing"] and data["spar"][0]["namn"] == "H"


def test_config_laddas():
    cfg = main.las_config()
    hem, saml = cfg["spar"]["hemmet"], cfg["spar"]["samlingen"]
    assert "Obsidian Green" in hem["profil"]            # från stil.md
    assert "Viktigt vid bedömningen" in hem["profil"]   # från tillagg
    assert "Chesterfield" in hem["profil"]
    assert "Sittmöbler" in hem["sokningar"] and "Kartor, glober och kuriosa" not in hem["sokningar"]
    assert "Evert Lundquist" in saml["profil"]          # från samlingsprofil.md
    assert "Glas" in saml["sokningar"]


def test_utlandsk_valuta_raknas_om():
    a = auctionet.tolka(dict(AUCTIONET_POST, currency="GBP", estimate=100))
    assert a.pris == 1300 and "≈ 1 300 kr" in a.pris_text


def test_blanda_kategorier():
    ann = [auctionet.tolka(dict(AUCTIONET_POST, id=i), k) for i, k in
           enumerate(["Möbler", "Möbler", "Möbler", "Belysning", "Konst och dekor"])]
    assert [a.kategori for a in main.blanda_kategorier(ann)[:3]] == ["Möbler", "Belysning", "Konst och dekor"]


def test_har_redan_och_bara_sverige():
    cfg = {"bara_sverige": True, "max_pris": 1000}
    spar = {"har_redan_ord": ["chesterfield"], "max_pris": 5000}
    a = auctionet.tolka(AUCTIONET_POST)  # 2000 kr: över gemensam gräns, under spårets
    assert main.forfiltrera(a, cfg, spar) is None
    assert "pris" in main.forfiltrera(a, cfg)
    a.titel = "SOFFA, Chesterfield"
    assert "har redan" in main.forfiltrera(a, cfg, spar)
    b = auctionet.tolka(dict(AUCTIONET_POST, currency="DKK"))
    assert "utanför Sverige" in main.forfiltrera(b, cfg, spar)


def test_sajt_max_per_sokord(tmp_path, monkeypatch):
    import sajt, json, re
    monkeypatch.setattr(sajt, "UT", tmp_path)
    db = Databas(tmp_path / "t.db")
    for i in range(5):
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i), "Konst")
        a.sokord = "persisk matta" if i < 4 else "jordglob"
        db.spara(a, 9, "x")
    db.con.execute("UPDATE sedda SET spar='hemmet'"); db.con.commit()
    cfg = {"_admins": {"per"}, "sajt_min_betyg": 8, "sajt_max_per_sokord": 2, "spar": {"hemmet": {"sokningar": {}}}}
    assert len(sajt.anvandarfynd(db, cfg)["per"]["poster"]) == 3


def test_sajt_visa_per_sokord_foljer_med_och_rang_satts(tmp_path, monkeypatch):
    """Allt följer med i datan; sidan döljer själv rang >= sajt_visa_per_sokord bakom "Visa alla"."""
    import json, sajt
    monkeypatch.setattr(sajt, "UT", tmp_path)
    db = Databas(tmp_path / "t.db")
    for i in range(4):
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i), "Konst")
        a.sokord = "persisk matta"
        db.spara(a, 9, "x")
    db.con.execute("UPDATE sedda SET spar='hemmet'"); db.con.commit()
    cfg = {"_admins": {"per"}, "sajt_min_betyg": 8, "sajt_visa_per_sokord": 5, "spar": {"hemmet": {"sokningar": {}, "publik": True}}}
    egna = sajt.anvandarfynd(db, cfg)["per"]
    assert egna["per_sokord"] == 5 and len(egna["poster"]) == 4
    assert sorted(p["rang"] for p in egna["poster"]) == [0, 1, 2, 3]
    sajt.bygg(db, cfg)
    assert json.loads((tmp_path / "data" / "fynd.json").read_text(encoding="utf-8"))["per_sokord"] == 5


def test_sajt_har_flikar_per_spar(tmp_path, monkeypatch):
    import sajt, json, re
    monkeypatch.setattr(sajt, "UT", tmp_path)
    db = Databas(tmp_path / "t.db")
    for i, sp in enumerate(["hemmet", "samlingen", "samlingen"]):
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i), "Glas")
        a.spar, a.sokord = sp, f"s{i}"
        db.spara(a, 9, "x")
    cfg = {"sajt_min_betyg": 8, "_admins": {"per"}, "spar": {"hemmet": {"namn": "The Reading Room", "sokningar": {"Möbler": []}},
                                         "samlingen": {"namn": "Samlingen", "sokningar": {"Glas": []}}}}
    data = sajt.anvandarfynd(db, cfg)["per"]
    assert [s["namn"] for s in data["spar"]] == ["The Reading Room", "Samlingen"]
    assert sorted(p["spar"] for p in data["poster"]) == ["hemmet", "samlingen", "samlingen"]


# ── Nya källor, testade mot riktig HTML som hämtats från sajterna ──
FIX = Path(__file__).parent / "fixtures"
FAST_TID = 1791000000  # före alla sluttider i fixturerna


def _las(namn):
    return (FIX / f"{namn}.html").read_text(encoding="utf-8")


def test_bukowskis(monkeypatch):
    from sources import bukowskis
    monkeypatch.setattr(bukowskis.time, "time", lambda: FAST_TID)
    r = bukowskis.tolka_sida(_las("bukowskis"), "Test")
    assert len(r) == 73
    sek = next(a for a in r if a.id == "1742747")
    assert sek.titel.startswith("Hans Lyberg") and sek.pris == 3800 and sek.valuta == "SEK"
    assert sek.url.endswith("/sv/lots/1742747-hans-lyberg-bagare-silver-boras-1811")
    assert sek.bilder[0].startswith("https://") and sek.slutar_ts
    eur = next(a for a in r if a.valuta == "EUR")
    assert "≈" in eur.pris_text
    monkeypatch.setattr(bukowskis.time, "time", lambda: 9e12)
    assert bukowskis.tolka_sida(_las("bukowskis")) == []  # utgångna sorteras bort


def test_myrorna(monkeypatch):
    from sources import myrorna
    monkeypatch.setattr(myrorna.time, "time", lambda: FAST_TID)
    r = myrorna.tolka_sida(_las("myrorna"), "Test")
    assert len(r) == 50
    a = r[0]
    assert a.id == "500523" and a.pris == 249 and "Ledande bud" in a.pris_text
    assert a.url.startswith("https://www.myrorna.se/shop/annons/") and a.bilder and a.slutar_ts


def test_stadsmissionen(monkeypatch):
    from sources import stadsmissionen
    r = stadsmissionen.tolka_sida(_las("stadsmissionen"))
    assert len(r) == 16 and all(a.pris and a.url.startswith("https://www.stadsmissionen.se/shop/produkt/") for a in r)
    assert not any(a.titel.startswith("Okänt märke") for a in r)
    monkeypatch.setattr(stadsmissionen, "_katalog", r)
    traffar = [a.titel for a in stadsmissionen.sok("skål blå", "Glas")]
    assert "Ljusgrön skål med blå fot" in traffar and len(traffar) < 5
    assert stadsmissionen.sok("skål blå", "Glas")[0].kategori == "Glas"
    assert stadsmissionen.sok("jordglob") == []


def test_stadsmissionen_huvudord():
    from sources import stadsmissionen
    from sources import Annons
    a = Annons(kalla="stadsmissionen", id="x", titel="Bokhylla i furu", url="u")
    assert stadsmissionen.matchar("bokhylla valnöt", a)
    assert not stadsmissionen.matchar("Erik Höglund", Annons(kalla="s", id="y", titel="Erik Johansson vas", url="u"))
    assert not stadsmissionen.matchar("byst brons", Annons(kalla="s", id="z", titel="Bysthållare", url="u"))


def test_blanda_varvar_kallor():
    ann = [auctionet.tolka(dict(AUCTIONET_POST, id=i), "Möbler") for i in range(5)]
    from sources import Annons
    ann.append(Annons(kalla="myrorna", id="m", titel="t", url="u", kategori="Möbler"))
    assert "myrorna" in [a.kalla for a in main.blanda_kategorier(ann)[:2]]


def test_region():
    import sajt
    assert sajt.region_for("auctionet", "Roslagens Auktionsverk, Norrtälje") == ("Norrtälje", "Stockholm")
    assert sajt.region_for("auctionet", "Kalmar Auktionsverk, Kalmar")[1] == "Östergötland, Småland och Blekinge"
    assert sajt.region_for("auctionet", "Hus, Gothenburg")[1] == "Västsverige och Värmland"
    assert sajt.region_for("auctionet", "Hus, Okändstad")[1] == "Övriga Sverige"
    assert sajt.region_for("stadsmissionen", "x")[1] == "Stockholm"
    assert sajt.region_for("myrorna", "Myrorna, Ropsten")[1] == "Stockholm"
    assert sajt.region_for("bukowskis", "Bukowskis, Hägersten") == ("Hägersten", "Stockholm")
    assert sajt.region_for("bukowskis", "Bukowskis, Göteborg")[1] == "Västsverige och Värmland"
    assert sajt.region_for("bukowskis", "Bukowskis") == ("Stockholm", "Stockholm")
    assert sajt.region_for("bukowskis", "Bukowskis, 126 30 Hägersten")[1] == "Stockholm"
    assert sajt.region_for("bukowskis", "Bukowskis, Bukowskis Malmö")[1] == "Skåne"
    assert sajt.region_for("bukowskis", "Bukowskis, Västberga Allé 3. 126 30 Hägersten -T13")[1] == "Stockholm"
    assert sajt.region_for("auctionet", "Hus, Lundby")[1] == "Övriga Sverige"  # inte "Lund"


def test_bukowskis_lotsida():
    from sources import bukowskis
    ort, beskrivning = bukowskis.tolka_lotsida(_las("bukowskis_lot"))
    assert ort == "Hägersten"
    assert "Björk" in beskrivning and "<" not in beskrivning


def test_prisjamforelse():
    import prisjamforelse as pj
    poster = [
        {"title": "ERIK HÖGLUND, vas, glas.", "state": "sold", "currency": "SEK", "highest_bid": 200, "ends_at": 2_000_000_000},
        {"title": "ERIK HÖGLUND, vaser, 2 st", "state": "sold", "currency": "SEK", "highest_bid": 600, "ends_at": 2_000_000_000},
        {"title": "Erik Höglund vas Boda", "state": "sold", "currency": "SEK", "highest_bid": 400, "ends_at": 2_000_000_000},
        {"title": "ERIK HÖGLUND, skål", "state": "sold", "currency": "SEK", "highest_bid": 9000, "ends_at": 2_000_000_000},  # fel typ
        {"title": "Große Vase im Stil von Erik Höglund", "state": "sold", "currency": "EUR", "highest_bid": 80, "ends_at": 2_000_000_000},
        {"title": "ERIK HÖGLUND, vas", "state": "unsold", "currency": "SEK", "highest_bid": None, "ends_at": 2_000_000_000},
        {"title": "ERIK HÖGLUND, vas", "state": "sold", "currency": "SEK", "highest_bid": 300, "ends_at": 1},  # för gammal
    ]
    priser = pj.tolka(poster, "Erik Höglund vas", gräns=1000)
    assert sorted(priser) == [200, 400, 600]
    res = pj.sammanfatta(priser)
    assert res["median"] == 400 and res["antal"] == 3 and res["lag"] <= 400 <= res["hog"]
    assert pj.sammanfatta([100, 200]) is None


def test_jamforelse_exempel_med_lankar():
    import prisjamforelse as pj
    poster = [
        {"id": 1, "title": "ERIK HÖGLUND, vas", "state": "sold", "currency": "SEK", "highest_bid": 200, "ends_at": 2_000_000_100,
         "url": "https://auctionet.com/en/1-erik-hoglund-vas"},
        {"id": 2, "title": "ERIK HÖGLUND, vaser, 2 st", "state": "sold", "currency": "SEK", "highest_bid": 600, "ends_at": 2_000_000_300},
        {"id": 3, "title": "ERIK HÖGLUND, vas", "state": "sold", "currency": "SEK", "highest_bid": 400, "ends_at": 2_000_000_200},
    ]
    ut = pj.tolka_poster(poster, "Erik Höglund vas", per_styck=True)
    assert [x["pris"] for x in ut] == [200, 300, 400]
    assert ut[0]["url"] == "https://auctionet.com/sv/1-erik-hoglund-vas"
    assert ut[1]["url"] == "https://auctionet.com/sv/2" and ut[1]["klubbat"] == 600 and ut[1]["styck"] == 2
    assert [x["slutade"] for x in pj.exempel(ut, 2)] == [2_000_000_300, 2_000_000_200]  # senast sålda först


def test_databas_jamforelse(tmp_path):
    db = Databas(tmp_path / "t.db")
    a = auctionet.tolka(AUCTIONET_POST, "Möbler")
    a.jamforsok = "bokhylla teak"
    db.spara(a, 9, "x")
    rader = db.behover_jamforelse(8)
    assert rader[0]["jamforsok"] == "bokhylla teak"
    db.spara_jamforelse(a.nyckel, "bokhylla teak", {"median": 1500, "lag": 1000, "hog": 2000, "antal": 7})
    assert db.behover_jamforelse(8) == []
    t = db.traffar(8)[0]
    assert t["jmf_median"] == 1500 and t["jmf_antal"] == 7
    assert t["jmf_exempel"] == []
    ex = [{"pris": 1400, "klubbat": 1400, "styck": 1, "titel": "BOKHYLLA, teak", "url": "https://auctionet.com/sv/9", "slutade": 1}]
    db.spara_jamforelse(a.nyckel, "bokhylla teak", {"median": 1500, "lag": 1000, "hog": 2000, "antal": 7, "exempel": ex})
    assert db.traffar(8)[0]["jmf_exempel"] == ex


EXPORT = {
    "anvandare": [{"user_id": "u1", "namn": "Per"}],
    "reaktioner": [
        {"user_id": "u1", "nyckel": "a:1", "typ": "gillar", "spar": "hemmet", "titel": "BOKSKÅP, mahogny"},
        {"user_id": "u1", "nyckel": "a:2", "typ": "ogillar", "spar": "hemmet", "titel": "MATTA, persisk"},
        {"user_id": "u1", "nyckel": "a:3", "typ": "kopt", "spar": "samlingen", "titel": "ERIK HÖGLUND, vas"},
    ],
    "anteckningar": [
        {"user_id": "u1", "typ": "gillar", "spar": None, "text": "Bankirlampa i mässing med grön kupa", "sokord": "bankirlampa mässing"},
        {"user_id": "u1", "typ": "har", "spar": "hemmet", "text": "Chesterfield-soffa", "sokord": None},
        {"user_id": "u1", "typ": "gillar", "spar": "samlingen", "text": "Lisa Larson", "sokord": "Lisa Larson"},
    ],
}


def test_smak_profil_och_sokningar():
    import smak
    cfg = {"spar": {
        "hemmet": {"profil": "BAS", "sokningar": {"Möbler": ["bokhylla"]}},
        "samlingen": {"profil": "BAS2", "sokningar": {"Glas": ["Lisa Larson"]}},
    }}
    smak.tillampa(cfg, EXPORT)
    hem, saml = cfg["spar"]["hemmet"], cfg["spar"]["samlingen"]
    assert "BOKSKÅP, mahogny" in hem["profil"] and "MATTA, persisk" in hem["profil"]
    assert "Chesterfield-soffa" in hem["profil"] and "ERIK HÖGLUND" not in hem["profil"]
    assert "Bankirlampa" in hem["profil"] and "Bankirlampa" in saml["profil"]  # utan spår gäller alla
    assert "ERIK HÖGLUND, vas" in saml["profil"]
    assert hem["sokningar"]["Från Min smak"] == ["bankirlampa mässing"]
    assert saml["sokningar"]["Från Min smak"] == ["bankirlampa mässing"]  # Lisa Larson fanns redan
    smak.tillampa(cfg, None)  # ingen data – inget händer


def test_smak_utan_token(monkeypatch):
    import smak
    monkeypatch.delenv("FYNDJAKT_BOT_TOKEN", raising=False)
    assert smak.hamta({"supabase": {"url": "u", "nyckel": "k"}}) is None


def test_sajten_ar_en_statisk_app():
    """Sidan ligger i site/ och läser Supabase direkt – samma projekt som config.yaml."""
    import json
    rot = Path(__file__).parent.parent / "site"
    cfg = main.las_config()["supabase"]
    app = (rot / "app.js").read_text(encoding="utf-8")
    assert cfg["url"] in app and cfg["nyckel"] in app and cfg["vapid"] in app
    html = (rot / "index.html").read_text(encoding="utf-8")
    assert 'rel="manifest"' in html and "apple-touch-icon" in html and 'id="f-login"' in html
    for fil in ["app.js", "logik.js", "fynd.js", "samling.js", "butik.js", "prisguide.js", "installningar.js", "stil.css"]:
        assert f'"{fil}"' in html and (rot / fil).exists()
    m = json.loads((rot / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert m["display"] == "standalone"
    for ikon in m["icons"]:
        assert (rot / ikon["src"]).exists()
    for data in ["prisguide", "stamplar", "checklista", "fototips"]:
        assert json.loads((rot / "data" / f"{data}.json").read_text(encoding="utf-8"))
    assert "fyndjakt-kann-igen" in app and "fyndjakt_ga_med" in app


def test_raddning_av_avklippt_svar():
    assert bedomning.tolka_svar('{"betyg": 7, "motivering": "Fin men avklip')[0] == 7
    assert bedomning.tolka_svar('```json\n{"betyg": "8", "motivering": "Bra", "jamforsok": "x"}')[:2] == (8, "Bra")
    assert bedomning.tolka_svar("Inget här")[1] == "Kunde inte tolka svaret"


def test_egna_bedomningsregler():
    anrop = {}

    class Falsk:
        class messages:
            @staticmethod
            def create(**kw):
                anrop.update(kw)
                return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"betyg":9,"motivering":"ok"}')])

    a = auctionet.tolka(AUCTIONET_POST)
    bedomning.bedom(a, "STIL", "m", Falsk, "SAMLARREGLER")
    assert "SAMLARREGLER" in anrop["system"] and "MYCKET kräsen" not in anrop["system"]
    bedomning.bedom(a, "STIL", "m", Falsk)
    assert "MYCKET kräsen" in anrop["system"]


# ── Flera användare ────────────────────────────────────────────────
EXPORT2 = {
    "anvandare": [{"user_id": "per-0000-aaaa", "namn": "Per", "admin": True},
                  {"user_id": "kompis-11-bbbb", "namn": "kompis", "admin": False}],
    "profiler": [
        {"id": 5, "user_id": "kompis-11-bbbb", "namn": "Sommarhuset", "beskrivning": "Allmoge och blått",
         "har_redan": "matbord\n- pinnstolar", "max_pris": 3000,
         "sokningar": {"Möbler": ["allmogeskåp", "  allmogeskåp ", "x", "pinnstol " * 20], "Porslin": ["Gustavsberg blå"]}},
        {"id": 6, "user_id": "kompis-11-bbbb", "namn": "Tomt", "sokningar": {}},
        {"id": 7, "user_id": "okand-medlem", "namn": "Ej medlem", "sokningar": {"A": ["b c"]}},
    ],
    "reaktioner": [
        {"user_id": "per-0000-aaaa", "typ": "gillar", "spar": "hemmet", "titel": "PERS BOKSKÅP"},
        {"user_id": "kompis-11-bbbb", "typ": "ogillar", "spar": "p5", "titel": "KOMPISENS MATTA"},
    ],
    "anteckningar": [
        {"user_id": "kompis-11-bbbb", "typ": "gillar", "spar": None, "text": "Blå kakelugn", "sokord": "kakelugn blå"},
        {"user_id": "per-0000-aaaa", "typ": "gillar", "spar": None, "text": "Glob", "sokord": "jordglob"},
    ],
}


def _cfg_med_anvandare():
    import smak
    cfg = {"spar": {"hemmet": {"namn": "Hem", "profil": "BAS", "sokningar": {"Möbler": ["bokhylla"]}}}}
    smak.tillampa(cfg, EXPORT2)
    return cfg


def test_anvandarprofiler_blir_spar():
    cfg = _cfg_med_anvandare()
    assert set(cfg["spar"]) == {"hemmet", "p5"}  # tom profil och icke-medlem hoppas över
    p5 = cfg["spar"]["p5"]
    assert p5["agare"] == "kompis-11-bbbb" and p5["max_pris"] == 3000 and p5["publik"] is False
    assert p5["sokningar"]["Möbler"][0] == "allmogeskåp" and len(p5["sokningar"]["Möbler"]) == 2
    assert all(len(q) <= 60 for qs in p5["sokningar"].values() for q in qs)
    assert "Allmoge och blått" in p5["profil"] and "pinnstolar" in p5["profil"]


def test_larande_haller_isar_anvandare():
    cfg = _cfg_med_anvandare()
    hem, p5 = cfg["spar"]["hemmet"], cfg["spar"]["p5"]
    assert "PERS BOKSKÅP" in hem["profil"] and "KOMPISENS MATTA" not in hem["profil"]
    assert "KOMPISENS MATTA" in p5["profil"] and "PERS BOKSKÅP" not in p5["profil"]
    assert hem["sokningar"]["Från Min smak"] == ["jordglob"]
    assert p5["sokningar"]["Från Min smak"] == ["kakelugn blå"]


def test_samma_annons_hos_flera_anvandare(monkeypatch):
    import main
    from sources import Annons
    anrop = []

    def falsk_sok(q, k, sidor=3):
        anrop.append(q)
        return [Annons("auctionet", "1", "Skåp", "u")]
    for mod in (main.auctionet, main.bukowskis, main.myrorna, main.stadsmissionen):
        monkeypatch.setattr(mod, "sok", falsk_sok)
    cfg = {"kallor": {"auctionet": True, "bukowskis": False, "myrorna": False, "stadsmissionen": False, "tradera": False},
           "spar": {"hemmet": {"namn": "H", "sokningar": {"M": ["skåp"]}},
                    "p5": {"namn": "K", "agare": "kompis-11-bbbb", "sokningar": {"M": ["skåp"]}}}}
    alla = main.hamta_alla(cfg)
    assert sorted(a.nyckel for a in alla) == ["auctionet:1", "kompis-1|auctionet:1"]
    assert {a.spar for a in alla} == {"hemmet", "p5"}


def test_tak_per_anvandare():
    import main
    from sources import Annons
    cfg = {"max_bedomningar_per_korning": 3, "max_bedomningar_per_anvandare": 2,
           "spar": {"h": {}, "p5": {"agare": "k"}}}
    k = [Annons("a", str(i), "t", "u", spar="h") for i in range(5)] + \
        [Annons("a", str(i), "t", "u", spar="p5", prefix="k|") for i in range(5)]
    ut = main.begransa(k, cfg)
    assert sum(a.spar == "h" for a in ut) == 3 and sum(a.spar == "p5" for a in ut) == 2


def test_egna_fynd_syns_inte_publikt(tmp_path, monkeypatch):
    import sajt, json, re
    from dataclasses import replace
    monkeypatch.setattr(sajt, "UT", tmp_path)
    db = Databas(tmp_path / "t.db")
    a = auctionet.tolka(AUCTIONET_POST, "Möbler")
    db.spara(replace(a, spar="hemmet"), 9, "PERSMOTIV")
    db.spara(replace(a, spar="p5", prefix="kompis-1|"), 9, "Kompisens")
    cfg = {"sajt_min_betyg": 8, "spar": {"hemmet": {"namn": "Hem", "sokningar": {"Möbler": []}},
                                         "p5": {"namn": "Sommarhuset", "agare": "kompis-11-bbbb", "sokningar": {"Möbler": []}}}}
    text = sajt.bygg(db, cfg).read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["poster"] == [] and data["spar"] == []  # inget publikt
    assert "Kompisens" not in text and "PERSMOTIV" not in text
    cfg["_admins"] = {"per-0000-aaaa"}
    egna = sajt.anvandarfynd(db, cfg)
    assert sorted(egna) == ["kompis-11-bbbb", "per-0000-aaaa"]
    assert [p["motivering"] for p in egna["per-0000-aaaa"]["poster"]] == ["PERSMOTIV"]
    assert [p["motivering"] for p in egna["kompis-11-bbbb"]["poster"]] == ["Kompisens"]
    assert egna["kompis-11-bbbb"]["spar"][0]["namn"] == "Sommarhuset"


def test_bevakningens_namn_och_sokord_styr_bedomningen():
    import smak
    t = smak.profiltext({"namn": "Tavlor", "beskrivning": "Gröna väggar och mörkt trä.",
                         "sokningar": {"Landskap": ["landskap olja", "Prins Eugen"]}})
    assert "«Tavlor»" in t and "landskap olja" in t and "Gröna väggar" in t
    assert "fel sort" in t


def test_batch_bedomning_med_reserv():
    from types import SimpleNamespace as NS
    class FalskBatches:
        def __init__(s): s.n = 0
        def create(s, requests): s.req = requests; return NS(id="b1", processing_status="in_progress")
        def retrieve(s, bid): s.n += 1; return NS(id=bid, processing_status="ended" if s.n > 1 else "in_progress")
        def results(s, bid):
            yield NS(custom_id="a0", result=NS(type="succeeded", message=NS(content=[NS(type="text", text='{"betyg": 9, "motivering": "Bra", "jamforsok": "x"}')])))
            yield NS(custom_id="a1", result=NS(type="errored"))
            yield NS(custom_id="a2", result=NS(type="succeeded", message=NS(content=[NS(type="text", text="trasigt")])))
    klient = NS(messages=NS(batches=FalskBatches()))
    ut = bedomning.bedom_batch({"a0": {}, "a1": {}, "a2": {}}, klient, intervall=0)
    assert ut == {"a0": (9, "Bra", "x")}  # a1 och a2 bedöms sedan direkt
    a = auctionet.tolka(AUCTIONET_POST)
    f = bedomning.forfragan(a, "PROFIL", "m", None)
    assert f["model"] == "m" and "PROFIL" in f["system"] and f["messages"][0]["content"][-1]["type"] == "text"


def test_webbnotis_kryptering_och_vapid():
    import base64, json, time
    import webbnotis as w
    from cryptography.hazmat.primitives.asymmetric import ec
    ua = ec.generate_private_key(ec.SECP256R1())
    auth = w._b64e(b"0123456789abcdef")
    kropp = w.kryptera(b'{"title":"Hej"}', w._b64e(w._publik_rad(ua)), auth)
    assert w.dekryptera(kropp, ua, auth) == b'{"title":"Hej"}'
    privat = w._b64e(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))
    h = w.vapid_huvud("https://web.push.apple.com/abc", privat)
    assert h.startswith("vapid t=") and ", k=B" in h
    data = json.loads(w._b64d(h.split("t=")[1].split(".")[1]))
    assert data["aud"] == "https://web.push.apple.com" and data["exp"] > time.time()


def test_morgonnotis():
    import webbnotis as w, time
    nu = time.time()
    fmt = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t))
    poster = [{"titel": "Gammal", "betyg": 10, "sedd": fmt(nu - 3 * 86400)},
              {"titel": "Ny bra", "betyg": 9, "sedd": fmt(nu - 3600)},
              {"titel": "Ny topp", "betyg": 10, "sedd": fmt(nu - 7200)},
              {"titel": "Ny medel", "betyg": 8, "sedd": fmt(nu - 3600)}]
    n = w.morgonnotis(poster, nu)
    assert n["title"] == "2 nya toppfynd i Fyndjakt" and "Ny topp" in n["body"]
    assert w.morgonnotis(poster[:1], nu) is None


def test_tradera_mot_riktigt_svar():
    import json
    from sources import tradera
    data = json.loads((FIX / "tradera.json").read_text(encoding="utf-8"))
    ann = [tradera.tolka(p, "Porslin") for p in tradera._poster(data)]
    ann = [a for a in ann if a]
    assert ann and all(a.url.startswith("https://www.tradera.com/item/") for a in ann)
    forsta = ann[0]
    assert forsta.pris == 350 and forsta.pris_text == "Köp nu 350 kr"
    assert forsta.bilder[0].startswith("https://img.tradera.net/images/") and "Skick: Gott skick" in forsta.beskrivning
    andra = ann[1]
    assert andra.pris == 99 and andra.pris_text.startswith("Bud 99 kr") and andra.slutar_ts


def test_forklaringar_vags_in_forst():
    import smak
    exp = {"anvandare": [{"user_id": "u1", "admin": True}], "anteckningar": [], "reaktioner": [
        {"user_id": "u1", "typ": "ogillar", "spar": "s", "titel": "ERIK HÖGLUND, vas, brun", "motivering": "Höglund i bärnsten."},
        {"user_id": "u1", "typ": "ogillar", "spar": "s", "titel": "ERIK HÖGLUND, skål, grön", "kommentar": "Fel färg: för mörk"},
        {"user_id": "u1", "typ": "gillar", "spar": "s", "titel": "ERIK HÖGLUND, vas, blå", "kommentar": "Färgen: klart koboltblått"}]}
    t = smak.profiltillagg(exp, "s", {"u1"})
    assert 'KUNDENS FÖRKLARING: "Färgen: klart koboltblått"' in t
    ogillar = t.split("INTE tyckte passade")[1]
    assert ogillar.index("skål, grön") < ogillar.index("vas, brun")  # med förklaring först
    assert "din bedömning då: Höglund i bärnsten." in t and "inte bara efter namnet" in t


def test_smakanalys_cache_och_profil(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    import smakanalys
    monkeypatch.setattr(smakanalys, "FIL", tmp_path / "s.json")
    anrop = []

    class Klient:
        class messages:
            @staticmethod
            def create(**kw):
                anrop.append(kw)
                return NS(content=[NS(type="text", text="Här är reglerna:\n- Gillar Höglund i klart blått, inte brunt.\n- Ogillar mörka träslag.")])
    exp = {"anvandare": [{"user_id": "u1", "admin": True}], "reaktioner": [
        {"user_id": "u1", "nyckel": "a:1", "typ": "gillar", "spar": "s", "titel": "HÖGLUND vas blå", "bild": "https://x/1.jpg"},
        {"user_id": "u1", "nyckel": "a:2", "typ": "ogillar", "spar": "s", "titel": "HÖGLUND vas brun", "motivering": "Bärnsten."},
        {"user_id": "u1", "nyckel": "a:3", "typ": "ogillar", "spar": None, "titel": "Skåp ek"}]}
    cfg = {"spar": {"s": {"namn": "S", "profil": "BAS", "sokningar": {}}}}
    smakanalys.analysera(cfg, exp, Klient())
    assert "klart blått" in cfg["spar"]["s"]["profil"] and cfg["spar"]["s"]["lardomar"].startswith("- Gillar")
    innehall = anrop[0]["messages"][0]["content"]
    assert innehall[0]["type"] == "image" and any("👎 HÖGLUND vas brun" in d.get("text", "") for d in innehall)
    # Samma reaktioner nästa natt: ingen ny fråga, men lärdomarna används ändå
    cfg2 = {"spar": {"s": {"namn": "S", "profil": "BAS", "sokningar": {}}}}
    smakanalys.analysera(cfg2, exp, Klient())
    assert len(anrop) == 1 and "klart blått" in cfg2["spar"]["s"]["profil"]


def test_sallning():
    from types import SimpleNamespace as NS
    ann = [auctionet.tolka(dict(AUCTIONET_POST, id=i, title=f"Sak {i}")) for i in range(5)]

    class Batches:
        def create(s, requests): s.req = requests; return NS(id="b")
        def retrieve(s, bid): return NS(processing_status="ended")
        def results(s, bid):
            for r in s.req:
                n = r["params"]["messages"][0]["content"].count("\n") + 1
                svar = "{" + ", ".join(f'"{i}": {i * 2}' for i in range(1, n + 1)) + "}"
                yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=NS(content=[NS(type="text", text=svar)])))
    b = Batches()
    ut = bedomning.salla({"s": ("PROFIL", ann)}, "m", NS(messages=NS(batches=b)), storlek=2)
    assert len(b.req) == 3 and "PROFIL" in b.req[0]["params"]["system"]
    assert ut[ann[0].nyckel] == 2 and ut[ann[1].nyckel] == 4 and ut[ann[4].nyckel] == 2
    assert bedomning.tolka_sallning('{"1": 7, "2": 12, "9": 3}', 3) == {1: 7, 2: 10}
    assert bedomning.tolka_sallning('{"1": 7, "2": 3', 3) == {1: 7, 2: 3}  # avklippt


def test_batch_som_droejer_raddas_och_resten_parallellt(monkeypatch):
    from types import SimpleNamespace as NS

    class Seg:
        def __init__(s): s.avbruten = False
        def create(s, requests): return NS(id="b")
        def retrieve(s, bid): return NS(id=bid, processing_status="ended" if s.avbruten else "in_progress")
        def cancel(s, bid): s.avbruten = True
        def results(s, bid):
            yield NS(custom_id="a0", result=NS(type="succeeded", message=NS(content=[NS(type="text", text='{"betyg": 8, "motivering": "Ok"}')])))
            yield NS(custom_id="a1", result=NS(type="canceled"))
    klient = NS(messages=NS(batches=Seg()))
    ut = bedomning.bedom_batch({"a0": {}, "a1": {}}, klient, max_vant=0, intervall=0)
    assert ut == {"a0": (8, "Ok", "")}
    a = auctionet.tolka(AUCTIONET_POST)
    monkeypatch.setattr(bedomning, "bedom", lambda an, p, m, k, r: (7, "Direkt", "x"))
    assert bedomning.bedom_parallellt([("a1", a, "P", None)], "m", object()) == {"a1": (7, "Direkt", "x")}


def test_slut_pa_krediter_stoppar_direkt(monkeypatch):
    import pytest
    a = auctionet.tolka(AUCTIONET_POST)
    anrop = []
    def bedom(*x):
        anrop.append(1)
        raise RuntimeError("Your credit balance is too low to access the Anthropic API.")
    monkeypatch.setattr(bedomning, "bedom", bedom)
    with pytest.raises(bedomning.SlutPaKrediter):
        bedomning.bedom_parallellt([("a0", a, "P", None), ("a1", a, "P", None), ("a2", a, "P", None)], "m", object())
    assert len(anrop) == 1


def test_grupp_bedomning():
    from types import SimpleNamespace as NS
    ann = []
    for i, sp in enumerate(["h", "h", "h", "s", "h", "h", "h"]):
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i, title=f"Sak {i}"))
        a.spar, a.bilder = sp, ["https://x/1.jpg", "https://x/2.jpg", "https://x/3.jpg"]
        ann.append(a)

    class B:
        def create(s, requests): s.req = requests; return NS(id="b")
        def retrieve(s, bid): return NS(id=bid, processing_status="ended")
        def results(s, bid):
            for r in s.req:
                n = sum(1 for d in r["params"]["messages"][0]["content"] if d["type"] == "text")
                poster = ", ".join(f'{{"nr": {i}, "betyg": {i + 5}, "motivering": "M{i}", "jamforsok": "j"}}' for i in range(1, n + 1) if i != 2)
                yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=NS(content=[NS(type="text", text=f"[{poster}]")])))
    b = B()
    ut = bedomning.bedom_grupper(ann, lambda a: "PROFIL-" + a.spar, lambda a: None, "m", NS(messages=NS(batches=b)), storlek=5)
    # h: 6 annonser -> grupper om 5 + 1; s: 1 -> totalt 3 anrop; profilen per spår
    assert len(b.req) == 3 and {"PROFIL-h" in r["params"]["system"] for r in b.req} == {True, False}
    bilder = [d for d in b.req[0]["params"]["messages"][0]["content"] if d["type"] == "image"]
    assert len(bilder) == 1 * 5  # en bild per annons
    assert ut[0] == (6, "M1", "j") and 1 not in ut  # nr 2 saknades i svaret -> bedöms sedan en och en
    assert bedomning.tolka_grupp('[{"nr": 1, "betyg": 9, "motivering": "A"}, {"nr": 2, "betyg": 4, "motiv', 2) == {1: (9, "A", "")}


def test_kategoriprofiler(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    import kategoriprofil
    monkeypatch.setattr(kategoriprofil, "FIL", tmp_path / "k.json")
    anrop = []

    class K:
        class messages:
            @staticmethod
            def create(**kw):
                anrop.append(kw)
                return NS(content=[NS(type="text", text=f"Kort profil för {kw['system'].split('«')[2].split('»')[0]}: Rörstrand, Gustavsberg, blått och grönt, 100–600 kr.")])
    cfg = {"spar": {"s": {"namn": "Samlingen", "profil": "HELA+REAKT", "profil_bas": "HELA PROFILEN",
                          "sokningar": {"Keramik": ["Rörstrand"], "Glas": ["Höglund"]}, "lardomar": "- Gillar klart blått."}}}
    korta = kategoriprofil.bygg(cfg, K())
    assert len(anrop) == 2 and korta[("s", "Keramik")].startswith("Kort profil för Keramik")
    assert kategoriprofil.bygg(cfg, K()) == korta and len(anrop) == 2  # sparad – inga nya anrop
    exp = {"anvandare": [{"user_id": "u", "admin": True}], "anteckningar": [], "reaktioner": [
        {"user_id": "u", "typ": "gillar", "spar": "s", "kategori": "Keramik", "titel": "SKÅL Blå Eld"},
        {"user_id": "u", "typ": "gillar", "spar": "s", "kategori": "Glas", "titel": "VAS Höglund"}]}
    a = auctionet.tolka(AUCTIONET_POST, "Keramik"); a.spar = "s"
    p = kategoriprofil.profil_for(a, cfg, exp, korta)
    assert "Kort profil för Keramik" in p and "Gillar klart blått" in p
    assert "SKÅL Blå Eld" in p and "VAS Höglund" not in p and "HELA" not in p
    a.kategori = "Okänd"
    assert kategoriprofil.profil_for(a, cfg, exp, korta) == "HELA+REAKT"


def test_bilder_forminskas(monkeypatch):
    import io, base64
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (1600, 1200), (20, 60, 200)).save(buf, "JPEG")
    class R:
        content = buf.getvalue()
        def raise_for_status(self): pass
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    monkeypatch.undo()  # ta bort autouse-stubben för _forminska men behåll requests-stubben nedan
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    bedomning._BILDER.clear()
    blk = bedomning.bildblock("https://x/stor.jpg")
    assert blk["source"]["type"] == "base64"
    img = Image.open(io.BytesIO(base64.b64decode(blk["source"]["data"])))
    assert max(img.size) == bedomning.BILD_MAX
    bedomning._BILDER.clear()
    monkeypatch.setattr(bedomning, "_forminska", lambda u: None)
    assert bedomning.bildblock("https://x/trasig.jpg")["source"] == {"type": "url", "url": "https://x/trasig.jpg"}


def test_sokord_pausas_och_kan_slas_pa(tmp_path):
    import sokordsvard
    db = Databas(tmp_path / "t.db")
    for i in range(45):
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i)); a.spar, a.sokord = "h", "silhuett"
        db.spara(a, 3, "nej")
    for i in range(45, 60):
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i)); a.spar, a.sokord = "h", "jordglob"
        db.spara(a, 9 if i == 50 else 4, "x")
    cfg = {"spar": {"h": {"sokningar": {"K": ["silhuett", "jordglob", "sextant"]}}}}
    exp = {"anvandare": [{"user_id": "u", "admin": True}], "sokord_val": []}
    assert sokordsvard.pausa(cfg, db, exp) == {("h", "silhuett")}
    assert cfg["spar"]["h"]["pausade"] == [{"sokord": "silhuett", "bedomda": 45}]
    exp["sokord_val"] = [{"user_id": "u", "spar": "h", "sokord": "silhuett", "aktiv": True},
                         {"user_id": "x", "spar": "h", "sokord": "jordglob", "aktiv": False}]  # annan användare: gäller inte
    assert sokordsvard.pausa(cfg, db, exp) == set()


def test_samma_foremal_ateranvander_betyg(tmp_path):
    db = Databas(tmp_path / "t.db")
    a = auctionet.tolka(dict(AUCTIONET_POST, id=1, title="Rörstrand Blå Eld – 6 st kaffekoppar med fat!"))
    a.spar = "s"; a.jamforsok = "Blå Eld kopp"
    db.spara(a, 9, "Fin Blå Eld.")
    ny = auctionet.tolka(dict(AUCTIONET_POST, id=2, title="RÖRSTRAND BLÅ ELD 6 st kaffekoppar med fat"))
    ny.spar = "s"
    t = db.tidigare_bedomning(ny)
    assert t and t["betyg"] == 9 and t["jamforsok"] == "Blå Eld kopp"
    ny.spar = "annat"
    assert db.tidigare_bedomning(ny) is None  # annat spår/annan användare
    kort = auctionet.tolka(dict(AUCTIONET_POST, id=3, title="Vas, Orrefors")); kort.spar = "s"
    db.spara(kort, 9, "x")
    kort2 = auctionet.tolka(dict(AUCTIONET_POST, id=4, title="VAS, Orrefors")); kort2.spar = "s"
    assert db.tidigare_bedomning(kort2) is None  # för allmän titel


def test_egen_modell(tmp_path):
    import egen_modell
    db = Databas(tmp_path / "t.db")
    for i in range(600):
        bra = i % 5 == 0
        a = auctionet.tolka(dict(AUCTIONET_POST, id=i, title=("Rörstrand Blå Eld skål" if bra else "Ulf Lundell cd skiva")))
        a.spar = "s"
        db.spara(a, 9 if bra else 2, "x")
    modeller = egen_modell.trana_per_spar(db)
    assert "s" in modeller
    ny_bra = auctionet.tolka(dict(AUCTIONET_POST, id=9001, title="Rörstrand Blå Eld skål, stor")); ny_bra.spar = "s"
    ny_dalig = auctionet.tolka(dict(AUCTIONET_POST, id=9002, title="Ulf Lundell cd")); ny_dalig.spar = "s"
    utan = auctionet.tolka(dict(AUCTIONET_POST, id=9003, title="Ulf Lundell cd")); utan.spar = "annat"
    behall, bort = egen_modell.sall(modeller, [ny_bra, ny_dalig, utan])
    assert ny_bra in behall and utan in behall and bort == [ny_dalig]


def test_kostnadsmatare():
    from types import SimpleNamespace as NS
    bedomning.KOSTNAD.clear()
    bedomning.registrera("Bedömning batch", NS(model="claude-haiku-4-5-20251001", usage=NS(input_tokens=1_000_000, output_tokens=100_000)), batch=True)
    bedomning.registrera("Smakanalys", NS(model="claude-sonnet-5-5", usage=NS(input_tokens=100_000, output_tokens=10_000)))
    r = bedomning.kostnadsrapport(kurs=10)
    assert r["Bedömning batch"]["usd"] == 0.75 and r["Smakanalys"]["usd"] == 0.3 and r["Totalt"]["kr"] == 10.5
    bedomning.KOSTNAD.clear()


def test_nekade_sokord_hamnar_i_profilen():
    import smak
    export = {"reaktioner": [], "anteckningar": [], "sokord_val": [
        {"user_id": "per", "spar": "samlingen", "sokord": "Ulrica Hydman-Vallien", "aktiv": False},
        {"user_id": "per", "spar": "samlingen", "sokord": "Erik Höglund", "aktiv": True},
        {"user_id": "annan", "spar": "samlingen", "sokord": "Stig Lindberg", "aktiv": False}]}
    text = smak.profiltillagg(export, "samlingen", {"per"})
    assert "SAGT NEJ" in text and "Ulrica Hydman-Vallien" in text
    assert "Höglund" not in text and "Lindberg" not in text


def test_nystart_ignorerar_gamla_reaktioner():
    import smak
    smak.NYSTART.clear(); smak.NYSTART["samlingen"] = "2026-10-13 23:30:00"
    try:
        gammal = {"user_id": "per", "spar": "samlingen", "typ": "gillar", "titel": "Gammal", "skapad": "2026-10-10T10:00:00+00:00"}
        ny = {"user_id": "per", "spar": "samlingen", "typ": "gillar", "titel": "Ny", "skapad": "2026-10-14T08:00:00+00:00"}
        assert not smak._galler(gammal, "samlingen", {"per"})
        assert smak._galler(ny, "samlingen", {"per"})
        text = smak.profiltillagg({"reaktioner": [gammal, ny], "anteckningar": []}, "samlingen", {"per"})
        assert "Ny" in text and "Gammal" not in text
    finally:
        smak.NYSTART.clear()


def test_omvardering_och_vantande_efter_nystart(tmp_path, monkeypatch):
    import time as t
    from sources import Annons
    db = Databas(tmp_path / "s.db")
    a = Annons(kalla="tradera", id="1", titel="Röd Eld kanna", url="u", spar="samlingen", slutar_ts=int(t.time()) + 86400,
               bilder=["b"], prefix="ab12|")
    db.spara(a, 9, "gammal smak")
    db.con.execute("UPDATE sedda SET sedd = '2026-10-01 10:00:00'")
    rader = db.att_omvardera({"samlingen": "2026-10-13 23:30:00"})
    assert [r["nyckel"] for r in rader] == ["ab12|tradera:1"]
    igen = main.fran_rad(rader[0])
    assert igen.nyckel == "ab12|tradera:1" and igen.bilder == ["b"] and igen.spar == "samlingen"
    db.spara(a, 7, "Ej bildgranskad – fler lovande på samma sökord")
    db.con.execute("UPDATE sedda SET sedd = '2026-10-01 10:00:00'")
    assert db.vantande({"samlingen": "2026-10-13 23:30:00"}) == {"ab12|tradera:1": None}
    assert db.vantande({}) == {"ab12|tradera:1": 7}


def test_tradera_ort_och_region():
    import sajt
    d = {"seller": {"alias": "x", "city": "SOLNA"}, "longDescription": "<p>Fin</p>"}
    assert tradera.ort_ur(d) == "Solna"
    assert sajt.region_for("tradera", "Tradera, Solna")[1] == "Stockholm"
    assert sajt.region_for("tradera", "Tradera, Göteborg")[1] == "Västsverige och Värmland"
    assert sajt.region_for("tradera", "Tradera")[1] == "Okänd ort"


# ── Flipp-spåret: betyg på pris i stället för smak ──────────────────

def test_flipp_betyg_kvoter():
    import flipp
    # Median 2 000 kr → netto 2 000 − Traderas provision 200 kr (10 %, högst 200) = 1 800 kr. Utan källa: ingen
    # köparprovision eller frakt.
    assert flipp.netto(2000) == 1800 and flipp.netto(1000) == 900 and flipp.netto(20) == 17   # minst 3 kr
    assert flipp.betyg(630, 2000, 5) == (10, 0.35)
    assert flipp.betyg(631, 2000, 5)[0] == 8
    assert flipp.betyg(900, 2000, 5)[0] == 8
    assert flipp.betyg(901, 2000, 5)[0] == 6
    assert flipp.betyg(1260, 2000, 5)[0] == 6
    assert flipp.betyg(1261, 2000, 5)[0] == 0         # sållas bort
    assert flipp.betyg(3000, 2000, 12)[0] == 0


def test_flipp_kalkyl_salj_pa_tradera():
    import flipp
    # Köp på Auctionet: 25 % köparprovision. 400 kr bud → 500 kr inköp, kvot 500 / 1 800.
    assert flipp.inkop(400, "auctionet") == 500 and flipp.inkop(400, "tradera") == 480 and flipp.inkop(400, "myrorna") == 400
    assert flipp.betyg(400, 2000, 5, kalla="auctionet")[0] == 10
    assert flipp.betyg(720, 2000, 5, kalla="auctionet")[0] == 8     # 900 / 1 800 = 0,5
    assert flipp.vinst(400, 2000, "auctionet") == 1300
    # Vinsten måste räcka: median 600 → netto 540.
    assert flipp.betyg(50, 600, 5) == (10, 50 / 540)                  # vinst 490 kr
    assert flipp.betyg(250, 600, 5)[0] == 0                           # vinst 290 kr – inte värt besväret
    assert flipp.betyg(10, 100, 5)[0] == 0                            # vinst 80 kr
    # Köp max: inköp högst halva nettot och minst 300 kr vinst.
    assert flipp.kop_max(2000) == 900 and flipp.kop_max(2000, "auctionet") == 720
    assert flipp.kop_max(1000, "tradera") == 370                      # netto 900 → 450 − 80 kr frakt
    assert flipp.kop_max(300) is None and flipp.kop_max(None) is None
    assert flipp.motivering(50, "Utrop 50 SEK", {"median": 300, "antal": 12}).endswith(
        "för lågt värde för att löna sig att sälja på Tradera.")


def test_flipp_saknad_median_och_for_fa_jamforelser():
    import flipp
    assert flipp.betyg(10, None, 12) == (0, None)
    assert flipp.betyg(10, 1000, 2) == (0, None)     # färre än 3 jämförelser
    assert flipp.betyg(10, 1000, None) == (0, None)
    assert flipp.betyg(None, 1000, 12) == (0, None)
    assert flipp.motivering(10, "Utrop 10 SEK", {"median": 1000, "antal": 2}).lower().startswith("för få jämförelser")
    assert flipp.motivering(10, "Utrop 10 SEK", None).lower().startswith("för få jämförelser")


def test_flipp_varning_sanker_betyget():
    import flipp
    assert flipp.betyg(450, 2000, 5, "kopia") == (7, 0.25)
    assert flipp.betyg(675, 2000, 5, "kopia")[0] == 5
    assert flipp.betyg(901, 2000, 5, "nagg i kanten")[0] == 3
    assert flipp.betyg(1350, 2000, 5, "skada")[0] == 0    # aldrig under 0
    assert flipp.betyg(450, 2000, 5, "  ")[0] == 10       # tom varning räknas inte


def test_flipp_motivering_och_kop_max():
    import flipp
    assert flipp.motivering(160, "Utrop 160 SEK", {"median": 2000, "antal": 12}, kalla="auctionet") == \
        "Utrop 160 kr, klubbas typiskt för 2 000 kr (12 jämförelser) – vinst ca 1 600 kr på Tradera, köp max 720 kr."
    m = flipp.motivering(1200, "Bud 1200 SEK", {"median": 4000, "antal": 7}, "nyproduktion")
    assert m.startswith("Bud 1 200 kr, klubbas typiskt för 4 000 kr") and m.endswith("Varning: nyproduktion.")
    a = auctionet.tolka(dict(AUCTIONET_POST, estimate=160, title="Berså <tekanna>"))
    assert flipp.notistext(a, 2000) == ("🔎 Flipp: Berså &lt;tekanna&gt; – utrop 160 kr, klubbas typiskt 2 000 kr, "
                                        "vinst ca 1 600 kr. " + a.url)


def test_flipp_tolkning_av_svar():
    import flipp
    text = ('[{"nr": 1, "jamforsok": "Berså tekanna", "identifierat": "Gustavsberg, Stig Lindberg, Berså", "varning": ""},'
            ' {"nr": 2, "jamforsok": "", "identifierat": "?"}, {"nr": 3, "jamforsok": "Lisa Larson lejon", "varn')
    assert flipp.tolka(text, 3) == {1: {"jamforsok": "Berså tekanna", "typ": "", "akthet_sakerhet": None,
                                        "identifierat": "Gustavsberg, Stig Lindberg, Berså", "varning": "",
                                        "styck": 1}}


def test_flipp_spar_ar_eget_och_sparar_falten(tmp_path):
    import flipp
    cfg = main.las_config()
    f = cfg["spar"]["flipp"]
    assert f["flipp"] and f["max_pris"] == 2000 and "Berså tekanna" in f["sokningar"]["Gustavsberg"]
    a = auctionet.tolka(dict(AUCTIONET_POST, title="Kopp, nyproduktion, Berså"))
    assert main.forfiltrera(a, cfg, f) == "titeln innehåller 'nyproduktion'"
    # Egen nyckel: samma annons kan finnas både i Samlingen och i flipp-spåret.
    b = main.replace(auctionet.tolka(AUCTIONET_POST), spar="flipp", prefix="flipp|")
    assert b.nyckel == "flipp|auctionet:5420356"
    db = Databas(tmp_path / "t.db")
    b.pris, b.pris_text = 150, "Utrop 150 SEK"
    info = {"jamforsok": "Berså tekanna", "identifierat": "Gustavsberg, Berså", "varning": ""}
    assert flipp.spara(db, b, info, {"median": 2000, "lag": 1500, "hog": 2500, "antal": 12}) == 10
    r = dict(db.con.execute("SELECT * FROM sedda").fetchone())
    assert r["kop_max"] == 720 and r["kvot"] == 187.5 / 1800 and r["vinst"] == 1612 and r["identifierat"] == "Gustavsberg, Berså"
    assert r["jmf_median"] == 2000 and r["motivering"].startswith("Utrop 150 kr")
    assert main.fran_rad(r).nyckel == b.nyckel
    # Budet steg: betyget räknas om utan nytt Claude-anrop.
    b.pris, b.pris_text = 600, "Bud 600 SEK"
    assert flipp.uppdatera_priser([b], db, cfg) == 1
    r = dict(db.con.execute("SELECT * FROM sedda").fetchone())
    assert r["betyg"] == 8 and r["motivering"].startswith("Bud 600 kr") and r["vinst"] == 1050
    assert flipp.uppdatera_priser([b], db, cfg) == 0      # inget ändrat – inget skrivs


def test_flipp_profil_gar_inte_via_smakinstruktionen(tmp_path, monkeypatch):
    """En hel körning: flipp-annonser får expertinstruktionen och prisbetyg, aldrig inredarens smakbedömning."""
    import json
    from types import SimpleNamespace as NS
    import flipp, kategoriprofil, prisjamforelse, sajt
    cfg = {"modell": "m", "min_betyg": 8, "sajt_min_betyg": 7, "egen_modell": False, "sallning": False,
           "spar": {"samlingen": {"namn": "Samlingen", "tillagg": "Gillar Berså.", "sokningar": {"Keramik": ["Berså"]}},
                    "flipp": {"namn": "Flipp", "flipp": True, "sokningar": {"Gustavsberg": ["Berså tekanna"]}}}}
    for s in cfg["spar"].values():
        s["profil"] = s["profil_bas"] = main.bygg_profil(s)
    smak_a = main.replace(auctionet.tolka(dict(AUCTIONET_POST, id=1, title="Berså fat")), spar="samlingen")
    flipp_a = main.replace(auctionet.tolka(dict(AUCTIONET_POST, id=2, title="Berså tekanna", estimate=150)),
                           spar="flipp", prefix="flipp|", sokord="Berså tekanna")

    class Batcher:
        def __init__(s): s.req = []
        def create(s, requests): s.req += requests; s.senaste = requests; return NS(id="b")
        def retrieve(s, bid): return NS(id=bid, processing_status="ended")
        def results(s, bid):
            for r in s.senaste:
                if "inredare" in r["params"]["system"]:
                    t = '[{"nr": 1, "betyg": 8, "motivering": "Smak", "jamforsok": "Berså fat"}]'
                else:
                    t = '[{"nr": 1, "jamforsok": "Berså tekanna", "identifierat": "Gustavsberg, Berså", "varning": ""}]'
                yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=NS(content=[NS(type="text", text=t)])))
    batcher = Batcher()
    klient = NS(messages=NS(batches=batcher))
    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr(main, "las_config", lambda: cfg)
    monkeypatch.setattr(main, "hamta_alla", lambda c, p=None: [smak_a, flipp_a])
    monkeypatch.setattr(main, "Databas", lambda: Databas(tmp_path / "t.db"))
    monkeypatch.setattr(main, "spara_rapport", lambda *x: None)
    monkeypatch.setattr(main, "tradera_orter", lambda db: 0)
    monkeypatch.setattr(bedomning, "_klient", lambda: klient)
    monkeypatch.setattr(kategoriprofil, "bygg", lambda c, k=None: {})
    monkeypatch.setattr(prisjamforelse, "jamfor", lambda fras, uteslut=(), per_styck=False, storlek=None: {"median": 2000, "lag": 1500, "hog": 2500,
                                                                            "antal": 12})
    monkeypatch.setattr(prisjamforelse, "salda_poster", lambda *a, **k: [{"pris": p, "titel": "Berså", "text": "", "slutade": 1}
                                                                         for p in [1500, 1800, 2000, 2000, 2200, 2500]])
    monkeypatch.setattr(sajt, "bygg", lambda db, c: None)
    monkeypatch.setattr(notis, "aktiverad", lambda: False)
    monkeypatch.delenv("FYNDJAKT_BOT_TOKEN", raising=False)
    assert main.main() == 0

    smakanrop = [r for r in batcher.req if "inredare" in r["params"]["system"]]
    flippanrop = [r for r in batcher.req if "expert på nordisk keramik" in r["params"]["system"]]
    assert len(smakanrop) == 1 and len(flippanrop) == 1
    assert "Berså tekanna" not in json.dumps(smakanrop[0]["params"]["messages"], ensure_ascii=False)
    assert "inredare" not in flippanrop[0]["params"]["system"]
    db = Databas(tmp_path / "t.db")
    rad = dict(db.con.execute("SELECT * FROM sedda WHERE nyckel = ?", (flipp_a.nyckel,)).fetchone())
    assert rad["betyg"] == 10 and rad["kop_max"] == 720 and rad["motivering"].startswith("Utrop 150 kr")
    assert db.con.execute("SELECT betyg FROM sedda WHERE nyckel = ?", (smak_a.nyckel,)).fetchone()[0] == 8


def test_flipp_falt_pa_sidan(tmp_path):
    import flipp, sajt
    db = Databas(tmp_path / "t.db")
    a = main.replace(auctionet.tolka(dict(AUCTIONET_POST, estimate=150)), spar="flipp", prefix="flipp|")
    flipp.spara(db, a, {"jamforsok": "Berså tekanna", "identifierat": "Gustavsberg, Berså", "varning": ""},
                {"median": 2000, "lag": 1500, "hog": 2500, "antal": 12})
    cfg = {"_admins": {"per"}, "spar": {"flipp": {"namn": "Flipp", "flipp": True, "sokningar": {"Gustavsberg": []}}}}
    ut = sajt.anvandarfynd(db, cfg)["per"]
    assert ut["spar"][0]["flipp"] is True
    p = ut["poster"][0]
    assert p["kop_max"] == 720 and p["vinst"] == 1612 and p["identifierat"] == "Gustavsberg, Berså" and p["jmf_antal"] == 12 and p["kvot"] < 0.35


def test_flipp_minst_fem_jamforelser():
    import flipp
    assert flipp.betyg(10, 1000, 4) == (0, None)
    assert flipp.betyg(10, 1000, 5)[0] == 10
    assert flipp.motivering(10, "Bud 10 kr", {"median": 1000, "antal": 4}).startswith("För få jämförelser")


def test_flipp_auktion_langt_kvar_betygsatts_inte_an():
    import flipp
    nu = int(time.time())
    jmf = {"median": 1000, "antal": 20}
    b, kvot, text = flipp.bedom_post(1, "Bud 1 kr", nu + 5 * 86400, jmf, nu=nu)
    assert b == 0 and kvot == 1 / 900 and text.startswith("Slutar om 5 dagar")
    assert flipp.bedom_post(1, "Bud 1 kr", nu + 86400, jmf, nu=nu)[0] == 10        # inom två dygn
    assert flipp.bedom_post(100, "Köp nu 100 kr", nu + 9 * 86400, jmf, nu=nu)[0] == 10  # fast pris väntar inte
    assert flipp.bedom_post(100, "Utrop 100 kr", None, jmf, nu=nu)[0] == 10
    assert flipp.pris_etikett("Ledande bud 1 kr") == "Bud"
    # Urvalet hoppar över dem (de kommer med en senare natt) – inga Claude-anrop i onödan.
    cfg = {"spar": {"flipp": {"flipp": True}}}
    tidig = main.replace(auctionet.tolka(dict(AUCTIONET_POST, id=1, ends_at=nu + 5 * 86400)), spar="flipp")
    snart = main.replace(auctionet.tolka(dict(AUCTIONET_POST, id=2, ends_at=nu + 3600)), spar="flipp")
    assert flipp.valj([tidig, snart], cfg, nu=nu) == [snart]


def test_flipp_utanfor_sortimentet_ger_noll(tmp_path):
    import flipp
    text = '[{"nr": 1, "jamforsok": "Almedahls tyg", "identifierat": "Almedahls", "varning": "", "utanfor": true}]'
    info = flipp.tolka(text, 1)[1]
    assert info["varning"] == flipp.UTANFOR
    assert flipp.bedom_post(90, "Bud 90 kr", None, {"median": 750, "antal": 13}, info["varning"])[::2] == \
        (0, "Utanför keramik, glas och design.")
    assert flipp.betyg(90, 750, 13, info["varning"])[0] == 0


def test_flipp_omidentifiering(tmp_path):
    db = Databas(tmp_path / "t.db")
    a = main.replace(auctionet.tolka(AUCTIONET_POST), spar="flipp", prefix="flipp|")
    db.spara(a, 10, "gammal")
    db.con.execute("UPDATE sedda SET sedd = '2026-09-01 23:00:00'"); db.con.commit()
    assert db.bedomda_fore("flipp", "2026-10-01 08:00:00") == {a.nyckel}
    db.spara(a, 7, "ny")  # sparas om med ny tid – identifieras inte igen
    assert db.bedomda_fore("flipp", "2026-10-01 08:00:00") == set()



def test_flipp_nyproduktion_pa_bilderna_ger_noll(tmp_path):
    """Picknick underlägg som bilderna visar är nyproduktion: betyg 0, inte −3."""
    import flipp
    text = ('[{"nr": 1, "jamforsok": "Marianne Westman Picknick", "typ": "underlägg", "identifierat": "Rörstrand, '
            'Picknick", "varning": "nyproduktion", "akthet_sakerhet": 0.9, "utanfor": false}]')
    info = flipp.tolka(text, 1)[1]
    assert info["jamforsok"] == "Marianne Westman Picknick underlägg"  # typen läggs till om den saknas
    assert info["akthet_sakerhet"] == 0.9
    jmf = {"median": 700, "antal": 32, "sakerhet": ""}
    b, kvot, motiv = flipp.bedom_post(55, "Bud 55 kr", None, jmf, info["varning"])
    assert b == 0 and motiv.startswith("Nyproduktion")
    assert flipp.betyg(55, 700, 32, "Nyproduktion (krönt R-logo)")[0] == 0
    assert flipp.betyg(55, 700, 32, "skada: nagg")[0] == 7          # kopia/skada: −3 som förut
    db = Databas(tmp_path / "t.db")
    a = main.replace(auctionet.tolka(dict(AUCTIONET_POST, estimate=55, title="Picknick underlägg")),
                     spar="flipp", prefix="flipp|")
    assert flipp.spara(db, a, info, jmf) == 0
    r = dict(db.con.execute("SELECT betyg, varning, akthet_sakerhet FROM sedda").fetchone())
    assert r == {"betyg": 0, "varning": "nyproduktion", "akthet_sakerhet": 0.9}
    # Bilderna: upp till 3 olika, samma bild i två storlekar räknas en gång, större än smakbedömningens.
    a.bilder = ["https://x/images/1/a.jpg", "https://x/medium/1/a.jpg", "https://x/b.jpg", "https://x/c.jpg",
                "https://x/d.jpg"]
    assert flipp.bilder_for(a) == ["https://x/images/1/a.jpg", "https://x/b.jpg", "https://x/c.jpg"]
    f = flipp.forfragan([a], "claude-sonnet-5-5")
    assert f["model"] == "claude-sonnet-5-5" and "ORIGINAL (produktionsperiod)" in f["system"]
    assert sum(1 for d in f["messages"][0]["content"] if d["type"] == "image") == 3


def test_flipp_jamforelse_utan_typ(monkeypatch):
    """För få sålda underlägg: typlös jämförelse, median × 0,4 och säkerhet låg – aldrig mot karotter/serviser."""
    import flipp, prisjamforelse
    anrop = []

    def salda(fras, sidor=3, nu=None, uteslut=(), per_styck=False):
        anrop.append((fras, uteslut))
        return []

    def jamfor(fras, uteslut=(), per_styck=False, storlek=None):
        anrop.append((fras, uteslut))
        return {"median": 700, "lag": 450, "hog": 1100, "antal": 32}
    monkeypatch.setattr(prisjamforelse, "salda_poster", salda)
    monkeypatch.setattr(prisjamforelse, "jamfor", jamfor)
    res = flipp.jamfor_typat("Picknick underlägg", "underlägg")
    assert res == {"median": 280, "lag": 180, "hog": 440, "antal": 32, "sakerhet": "låg"}
    assert anrop[0][0] == "Picknick underlägg" and anrop[1][0] == "Picknick"
    assert "karott" in anrop[1][1] and "servis" in anrop[1][1] and "kanna" in anrop[1][1]
    assert flipp.motivering(55, "Bud 55 kr", res).startswith(
        "Bud 55 kr, klubbas typiskt för 280 kr (32 jämförelser) (jämförelse utan typ) – för lågt värde")
    # Med tillräckligt många sålda av typen används den typade jämförelsen som den är.
    monkeypatch.setattr(prisjamforelse, "salda_poster", lambda fras, sidor=3, nu=None, uteslut=(), per_styck=False:
                        [{"pris": 150, "titel": "Picknick underlägg", "text": "", "slutade": 1} for _ in range(8)])
    assert flipp.jamfor_typat("Picknick underlägg", "underlägg")["sakerhet"] == ""
    # Prisjämförelsen sorterar bort serviser och karotter för små föremål.
    poster = [{"state": "sold", "currency": "SEK", "highest_bid": p, "ends_at": 0, "title": t} for p, t in
              [(100, "Picknick underlägg 6 st"), (2000, "Picknick servis 40 delar med underlägg"),
               (900, "Picknick karott och underlägg")]]
    assert prisjamforelse.tolka(poster, "Picknick underlägg", 0, flipp.STORA_TYPER) == [100]


def test_flipp_uteslut_ord_i_titeln():
    cfg = main.las_config()
    f = cfg["spar"]["flipp"]
    for titel in ["Picknick underlägg med kork", "Muminmugg By Arabia", "Berså kopp Made in Thailand",
                  "Nytt i kartong Mumin", "Lisa Larson K-Studion katt", "Arabia Paratiisi 2010-tal"]:
        a = auctionet.tolka(dict(AUCTIONET_POST, title=titel, description=""))
        assert main.forfiltrera(a, cfg, f), titel
    # Bara titeln och hela ord: "som nytt" i beskrivningen och "nyttig" i titeln fäller inte.
    a = auctionet.tolka(dict(AUCTIONET_POST, title="Kåge Argenta vas, nyttig storlek", description="Som nytt skick."))
    assert main.forfiltrera(a, cfg, f) is None


def test_miniatyr_skalas_och_kodas():
    import base64
    import io
    from PIL import Image
    import bilder
    ut = io.BytesIO()
    Image.effect_noise((900, 600), 60).convert("RGB").save(ut, "PNG")  # brus – svårast att komprimera
    data_url, bredd, hojd = bilder.mini(ut.getvalue())
    assert data_url.startswith("data:image/jpeg;base64,")
    assert (bredd, hojd) == (200, 133)
    assert len(data_url) < 15_000
    assert Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1]))).size == (200, 133)


def test_miniatyr_ateranvander_bedomningens_bild(monkeypatch):
    import base64
    import io
    from PIL import Image
    import bilder
    ut = io.BytesIO()
    Image.new("RGB", (400, 300), "brown").save(ut, "JPEG")
    bedomning._BILDER["https://x/a.jpg"] = base64.b64encode(ut.getvalue()).decode()
    bedomning._BILDER["https://x/trasig.jpg"] = None
    monkeypatch.setattr(bilder, "_hamta", lambda url: (_ for _ in ()).throw(AssertionError("hämtade igen")))
    assert bilder.bytes_for("https://x/a.jpg") == ut.getvalue()
    assert bilder.bytes_for("https://x/trasig.jpg") is None
    import flipp
    monkeypatch.setitem(flipp._BILDER, "https://x/stor.jpg", base64.b64encode(b"640px").decode())
    assert bilder.bytes_for("https://x/stor.jpg") == b"640px"      # flipp-spårets större bild duger också


def test_jamforelse_per_styck():
    import prisjamforelse as pj
    assert [pj.styck_i(t) for t in ["WILHELM KÅGE. Vaser, 2 st, Argenta", "Tallrikar, 5 delar, Valencia",
                                    "Figuriner, ett par, Eva och Adam", "Mon Amie, tre st koppar", "Berså tekanna",
                                    "Vas 16 cm", "Picknick, parti"]] == [2, 5, 2, 3, 1, 1, 1]
    poster = [{"state": "sold", "currency": "SEK", "highest_bid": p, "ends_at": 0, "title": t} for p, t in
              [(1300, "Kåge Argenta vaser, 2 st"), (700, "Kåge Argenta vas"), (2100, "Argenta vaser 3 st")]]
    assert pj.tolka(poster, "Argenta vas") == [1300, 700, 2100]
    assert pj.tolka(poster, "Argenta vas", per_styck=True) == [650, 700, 700]


def test_flipp_annons_med_flera_foremal():
    import flipp
    text = ('[{"nr": 1, "jamforsok": "Kåge Argenta vas", "typ": "vas", "identifierat": "Gustavsberg, Kåge, Argenta", '
            '"varning": "", "antal": 2, "blandat": false},'
            ' {"nr": 2, "jamforsok": "Kähler Hammershøi ljusstake", "typ": "ljusstake", "identifierat": "Kähler", '
            '"varning": "", "antal": 5, "blandat": true},'
            ' {"nr": 3, "jamforsok": "Berså tekanna", "typ": "tekanna", "identifierat": "Berså", "varning": "nyproduktion",'
            ' "antal": "x", "blandat": true}]')
    info = flipp.tolka(text, 3)
    assert info[1]["styck"] == 2 and info[1]["varning"] == ""
    assert info[2]["styck"] == 5 and info[2]["varning"] == flipp.BLANDAT
    assert info[3]["styck"] == 1 and info[3]["varning"] == "nyproduktion"   # nyproduktion går före blandat
    # Två vaser à 1 300 kr: annonsens värde är 2 600 kr, inte 1 300.
    jmf = {"median": 1300, "antal": 12, "styck": 2}
    assert flipp.varde(jmf) == 2600
    b, kvot, text = flipp.bedom_post(400, "Bud 400 kr", None, jmf, kalla="auctionet")
    assert b == 10 and text.startswith("Bud 400 kr, klubbas typiskt för 2 600 kr (2 st à 1 300 kr, 12 jämförelser)")
    assert flipp.bedom_post(400, "Bud 400 kr", None, {**jmf, "styck": 1}, kalla="auctionet")[0] == 8
    # Blandat parti: går inte att jämföra – 0 och en förklaring.
    b, _, text = flipp.bedom_post(130, "Bud 130 kr", None, {"median": 1577, "antal": 9, "styck": 5}, flipp.BLANDAT)
    assert b == 0 and text.startswith("Blandat parti – olika sorters föremål")


def test_flipp_sparar_styck_och_raknar_om(tmp_path):
    import flipp
    cfg = {"spar": {"flipp": {"flipp": True}}}
    db = Databas(tmp_path / "t.db")
    a = main.replace(auctionet.tolka(dict(AUCTIONET_POST, estimate=300, title="Kåge Argenta vaser, 2 st")),
                     spar="flipp", prefix="flipp|")
    info = {"jamforsok": "Kåge Argenta vas", "identifierat": "Argenta", "varning": "", "styck": 2}
    assert flipp.spara(db, a, info, {"median": 1300, "lag": 1000, "hog": 1600, "antal": 12}) == 10
    r = dict(db.con.execute("SELECT * FROM sedda").fetchone())
    assert r["styck"] == 2 and r["jmf_median"] == 1300 and r["kop_max"] == 960 and r["vinst"] == 2025
    a.pris, a.pris_text = 700, "Bud 700 SEK"            # budet steg – värdet gäller fortfarande båda vaserna
    assert flipp.uppdatera_priser([a], db, cfg) == 1
    r = dict(db.con.execute("SELECT * FROM sedda").fetchone())
    assert r["betyg"] == 8 and r["vinst"] == 1525 and "2 st à 1 300 kr" in r["motivering"]


def test_samlingen_blir_har_redan(monkeypatch):
    """Fyndjakt läser samlingen på sajten som "har redan" – utom serier profilen jagar fler delar av."""
    import smak
    samling = [
        {"user_id": "per", "id": "a", "namn": "Vas, Eterna", "tillverkare": "Rörstrand", "serie": "Eterna", "lada": "egen"},
        {"user_id": "per", "id": "b", "namn": "Tallrik 23 cm", "tillverkare": "Rörstrand", "serie": "Blå Eld", "lada": "egen"},
        {"user_id": "per", "id": "c", "namn": "Skål", "tillverkare": "Okänd", "serie": "", "lada": "oklart"},
        {"user_id": "kompis", "id": "d", "namn": "Lampa", "tillverkare": "Luxus", "serie": "", "lada": "egen"},
    ]
    rader = smak.har_redan_rader(samling, {"per"}, ["Blå Eld"])
    assert rader == ["Vas, Eterna (Rörstrand, Eterna)", "Skål"]
    assert smak.har_redan_rader(samling, {"kompis"}) == ["Lampa (Luxus)"]
    # Vävs in i profilen för smakspåren men inte för flipp-spåret.
    monkeypatch.setattr(smak, "samling_har_redan", lambda cfg: samling)
    cfg = {"spar": {"samlingen": {"profil": "P", "sokningar": {}, "har_redan_undantag": ["Blå Eld"]},
                    "flipp": {"profil": "F", "sokningar": {}, "flipp": True}}}
    smak.tillampa(cfg, {"anvandare": [{"user_id": "per", "admin": True}], "reaktioner": [], "anteckningar": []})
    assert "Vas, Eterna (Rörstrand, Eterna)" in cfg["spar"]["samlingen"]["profil"] and "Blå Eld" not in cfg["spar"]["samlingen"]["profil"]
    assert cfg["spar"]["flipp"]["profil"] == "F"
    # Går inte databasen att nå fortsätter körningen utan samlingen.
    monkeypatch.setattr(smak, "samling_har_redan", lambda cfg: (_ for _ in ()).throw(RuntimeError("nere")))
    cfg = {"spar": {"s": {"profil": "P", "sokningar": {}}}}
    smak.tillampa(cfg, {"anvandare": [], "reaktioner": [], "anteckningar": []})
    assert cfg["spar"]["s"]["profil"] == "P"


# ── Omvärderingen av samlingen ─────────────────────────────────────────

def _post(pris, titel, sald=True, beskrivning="", ends=FRAMTID - 86400 * 400):
    return {"id": 1, "currency": "SEK", "state": "sold" if sald else "unsold", "highest_bid": pris if sald else 0,
            "title": titel, "description": beskrivning, "ends_at": ends, "bids": []}


def test_hojd_ur_text():
    import vardering
    assert vardering.hojd("Vas, höjd 25 cm") == 25 and vardering.hojd("VAS, Orrefors, höjd ca 25,5 cm.") == 25.5
    assert vardering.hojd("Vas 18 cm hög") == 18 and vardering.hojd("Vas, 22 cm") == 22
    assert vardering.hojd("H. 12 cm, diameter 9 cm") == 12
    assert vardering.hojd('Vas "Stella Polaris", klart glas') is None
    assert vardering.hojd("Skål Ø 20 cm") is None and vardering.hojd("Akvarell ca 100×60 cm") is None


def test_avslutade_med_osalda():
    import prisjamforelse
    poster = [_post(300, "VAS, Stella Polaris, Orrefors", beskrivning="<p>Höjd 12 cm.</p>"),
              _post(0, "VAS, Stella Polaris", sald=False),
              _post(500, "SKÅL, Orrefors"),                                   # fel sökord
              dict(_post(400, "Vas Stella Polaris"), currency="EUR")]          # fel valuta
    ut = prisjamforelse.avslutade_ur(poster, "Stella Polaris vas")
    assert [(p["pris"], p["sald"]) for p in ut] == [(300, True), (0, False)]
    assert "Höjd 12 cm." in ut[0]["text"]


def test_vardering_jamfor_samma_storlek():
    import vardering
    from datetime import date
    sma = [{"pris": p, "sald": True, "titel": "Vas Stella Polaris", "text": "Vas Stella Polaris höjd 12 cm"} for p in (200, 250, 300, 350)]
    stora = [{"pris": p, "sald": True, "titel": "Vas Stella Polaris", "text": "Vas Stella Polaris höjd 26 cm"} for p in (800, 900, 1100)]
    osalda = [{"pris": 0, "sald": False, "titel": "Vas Stella Polaris", "text": "Vas Stella Polaris höjd 24 cm"}]
    alla = sma + stora + osalda
    # Utan känd höjd: alla storlekar blandas.
    res = vardering.vardera({"namn": "Vas Stella Polaris", "kategori": "Glas"}, alla, date(2026, 10, 30))
    assert res["median"] == 350 and res["antal"] == 7 and res["uppdatera"] and not res["storleksfiltrerat"]
    assert res["andel_osald"] == 0.12 and "12 % osålda" in res["text"]
    # Höjden i namnet: bara de stora jämförs.
    res = vardering.vardera({"namn": "Vas Stella Polaris, höjd 25 cm", "kategori": "Glas"}, alla, date(2026, 10, 30))
    assert res["median"] == 900 and res["antal"] == 3 and res["storleksfiltrerat"] and res["osalda"] == 1
    assert res["text"] == ("Auctionet 30 okt 2026: 3 sålda, median 900 kr (800–1 100 kr), 25 % osålda"
                           " – jämfört med föremål 19–31 cm höga.")
    # För få i samma storlek: blandade storlekar och det sägs.
    res = vardering.vardera({"namn": "Vas, höjd 50 cm", "kategori": "Glas"}, alla, date(2026, 10, 30))
    assert not res["storleksfiltrerat"] and "för få i samma storlek (50 cm)" in res["text"]
    # Konst jämförs aldrig på mått.
    assert vardering.vardera({"namn": "Akvarell 25 cm", "kategori": "Konst"}, alla)["storlek"] is None


def test_vardering_tunt_underlag_andrar_inget():
    import vardering
    from datetime import date
    poster = [{"pris": 700, "sald": True, "titel": "Träsnitt Hyodo", "text": ""},
              {"pris": 0, "sald": False, "titel": "Träsnitt Hyodo", "text": ""}]
    res = vardering.vardera({"namn": "Träsnitt", "kategori": "Konst"}, poster, date(2026, 10, 30))
    assert not res["uppdatera"] and "median" not in res
    assert res["text"] == "Auctionet 30 okt 2026: för få sålda (1) – värdet är inte ändrat, 1 osålda."
    # Sålda partier räknas per styck.
    par = [{"pris": 1000, "sald": True, "titel": f"Vaser, 2 st, Stella Polaris {i}", "text": ""} for i in range(3)]
    assert vardering.vardera({"namn": "Vas", "kategori": "Glas"}, par)["median"] == 500
    # Ett föremål som är ett parti: styckmedian × antal, rabatt för stora partier, märkt ungefärligt.
    tre = vardering.vardera({"namn": "Fat", "kategori": "Keramik & porslin", "antal": 3}, par, date(2026, 11, 3))
    assert tre["median"] == 1500 and tre["styckmedian"] == 500 and tre["parti"] == 3
    assert tre["text"] == "Auctionet 3 nov 2026: 3 sålda partier, median 500 kr per styck × 3 delar ≈ 1 500 kr för partiet, ungefärligt."
    sextio = vardering.vardera({"namn": "Servis", "antal": 60}, par)
    assert sextio["median"] == 18000 and "× 0.6 (partirabatt)" in sextio["text"]
    # Ett parti jämförs helst med sålda partier: ensamma "Snapsglas" för 1 400 kr är i verkligheten tolv glas.
    blandat = par + [{"pris": 1400, "sald": True, "titel": "ORREFORS. Snapsglas", "text": ""} for _ in range(5)]
    atta = vardering.vardera({"namn": "Snapsglas", "antal": 8}, blandat, date(2026, 11, 3))
    assert atta["bara_partier"] and atta["styckmedian"] == 500 and atta["antal"] == 3 and "3 sålda partier" in atta["text"]
    ett = vardering.vardera({"namn": "Snapsglas"}, blandat)
    assert not ett["bara_partier"] and ett["antal"] == 8


def test_omvardering_andrar_bara_det_som_ar_sakert():
    """Fall från första körningen (30 okt 2026) som inte får ändras automatiskt – och ett som får."""
    import vardering
    res = lambda median, antal=20: {"uppdatera": True, "median": median, "antal": antal}
    stella = {"kategori": "Glas", "antal": 1, "tillverkare": "Vicke Lindstrand, Orrefors", "serie": "Stella Polaris", "auk_median": 300}
    assert vardering.beslut(stella, res(200), "Stella Polaris vas") == (True, "")
    # Stora partier ändras aldrig automatiskt (värdet är ungefärligt) men blir förslag; små partier (≤ 3) behandlas som ett föremål.
    odon = {"kategori": "Keramik & porslin", "antal": 60, "tillverkare": "Gustavsberg", "serie": "Odon", "auk_median": 4000}
    skal = vardering.beslut(odon, res(11736), "Gustavsberg Odon")[1]   # 326 kr/st × 60 × 0,6 – partiets värde, som vardera() nu lämnar
    assert skal.startswith("parti om 60") and vardering.foreslas(res(11736), skal, 4000)
    fat = {"kategori": "Keramik & porslin", "antal": 3, "tillverkare": "Rörstrand", "serie": "Valentine", "auk_median": 500}
    assert vardering.beslut(fat, res(600), "Rörstrand Valentine fat") == (True, "")
    # Allmänt sökord som inte nämner tillverkare eller serie (och okänd tillverkare ändras aldrig automatiskt).
    skal = {"kategori": "Glas", "antal": 1, "tillverkare": "Okänd", "serie": "", "auk_median": 200}
    assert vardering.beslut(skal, res(250), "blå glasskål")[1].startswith("osäker attribution")
    assert "för allmänt sökord" in vardering.beslut(dict(skal, tillverkare="Boda"), res(250), "blå glasskål")[1]
    # Tiofaldig ändring: Kåge-vaser i stället för en osignerad Gustavsberg-vas, eller fel sorts föremål.
    vas = {"kategori": "Keramik & porslin", "antal": 1, "tillverkare": "Gustavsberg", "serie": "", "auk_median": 400}
    assert "stor ändring (×21.2)" in vardering.beslut(vas, res(8500), "Gustavsberg blå vas")[1]
    tuna = {"kategori": "Keramik & porslin", "antal": 1, "tillverkare": "Rörstrand", "serie": "Tuna", "auk_median": 400}
    assert "stor ändring" in vardering.beslut(tuna, res(24), "Rörstrand Tuna Stålhane")[1]
    # Konst, låst värde, för få sålda.
    lundquist = {"kategori": "Konst", "antal": 1, "tillverkare": "Evert Lundquist", "serie": "", "auk_median": 1500,
                 "anteckning": "Skickad till Bukowskis. Värdet orört tills svar kommit."}
    assert vardering.beslut(lundquist, res(1200), "Evert Lundquist teckning")[1] == "värdet är låst i anteckningen"
    assert vardering.beslut(dict(lundquist, anteckning=""), res(1200), "Evert Lundquist teckning")[1].startswith("konst")
    assert vardering.beslut(stella, res(200, antal=4), "Stella Polaris vas")[1] == "bara 4 sålda"
    assert vardering.beslut(stella, {"uppdatera": False, "antal": 1}, "Stella Polaris vas")[1] == "för få sålda (1)"
    # Andra körningen: serien måste finnas i sökordet, och osäker attribution ändras aldrig automatiskt.
    assert "för allmänt sökord" in vardering.beslut(stella, res(200), "Vicke Lindstrand vas glas")[1]
    spiral = {"kategori": "Keramik & porslin", "antal": 1, "tillverkare": "Ingrid Atterberg, Upsala-Ekeby",
              "serie": "Spiral, modell 2050", "auk_median": 475}
    assert "för allmänt sökord" in vardering.beslut(spiral, res(350), "Atterberg Upsala-Ekeby vas")[1]
    assert vardering.beslut(spiral, res(350), "Atterberg Spiral")[0]
    hajtand = {"kategori": "Glas", "antal": 1, "tillverkare": "Gunnar Nylund, Strömbergshyttan (trolig)", "serie": "Hajtand", "auk_median": 700}
    assert vardering.beslut(hajtand, res(652), "Nylund Hajtand")[1].startswith("osäker attribution")
    nana = {"kategori": "Skulptur", "antal": 1, "tillverkare": "Okänd (i stil med Niki de Saint Phalle)", "serie": "Nana", "auk_median": 900}
    assert vardering.beslut(nana, res(1104), "Nana skulptur Niki de Saint Phalle")[1].startswith("osäker attribution")
    # Utan serie räcker tillverkaren.
    landberg = {"kategori": "Glas", "antal": 1, "tillverkare": "Nils Landberg, Orrefors", "serie": "", "auk_median": 400}
    assert vardering.beslut(landberg, res(300), "Nils Landberg Orrefors vas")[0]


def test_vilka_som_blir_forslag():
    import vardering
    res = {"uppdatera": True, "median": 175, "antal": 42}
    assert vardering.foreslas(res, "stor ändring (×0.4) – kontrollera")
    assert vardering.foreslas(res, "konst – unika verk, jämför själv")
    assert vardering.foreslas(res, "parti om 60 – ungefärligt (styckmedian × antal med rabatt), granska")   # partier blir förslag
    assert not vardering.foreslas(res, "värdet är låst i anteckningen")
    assert not vardering.foreslas({"uppdatera": False, "antal": 1}, "för få sålda (1)")
    # Orimligt långt från nuvarande värde: sökningen har träffat fel sorts föremål – föreslås inte.
    assert vardering.foreslas(res, "stor ändring (×0.4) – kontrollera", 400)            # 400 → 175
    assert not vardering.foreslas({**res, "median": 24}, "osäker attribution", 400)      # Tuna-ugnsform
    assert not vardering.foreslas({**res, "median": 8500}, "stor ändring (×21.2)", 400)  # blå Gustavsberg-vas


def test_kopt_flodet_hanger_ihop():
    """Köpt-flödet: databasen numrerar (FJ-nummer), funktionen skriver texter, och både Butik och Fynd använder App.kopt."""
    rot = Path(__file__).resolve().parent.parent
    mig = (rot / "supabase/migrations/20261031100000_samling_nummer_texter.sql").read_text(encoding="utf-8")
    assert "samling_nummer_seq" in mig and "annons_text" in mig and "proveniens" in mig
    fn = (rot / "supabase/functions/fyndjakt-kann-igen/index.ts").read_text(encoding="utf-8")
    assert 'kropp.typ === "beskriv"' in fn and "BESKRIV_INSTRUKTION" in fn
    assert 'kropp.typ === "om"' in fn and "wikipedia.org" in fn
    assert 'kropp.typ === "chatt"' in fn and "TILLATNA_LANKAR" in fn  # chatten läser bara länkar från kända sajter  # Läs mer om pjäsen, grundad på Wikipedia
    assert "kommentar" in fn and "salda" in fn  # guidad identifiering: rättelser och sålda titlar från Auctionet
    for fil in ("butik.js", "fynd.js"):
        assert "App.kopt(" in (rot / "site" / fil).read_text(encoding="utf-8")
    assert '"FJ-" + String(it.nummer).padStart(4, "0")' in (rot / "site/app.js").read_text(encoding="utf-8")


def test_jamforelse_samma_storlek(monkeypatch):
    """En 11 cm vas jämförs bara med sålda vaser i ungefär samma höjd – inte med stora vaser som heter likadant."""
    import flipp, prisjamforelse
    from sources import Annons
    def p(pris, h):
        return {"pris": pris, "klubbat": pris, "styck": 1, "titel": "GUNNAR NYLUND. Vas, chamotte", "url": "u", "slutade": 1,
                "text": f"GUNNAR NYLUND. Vas, chamotte, Rörstrand. Höjd {h} cm."}
    poster = [p(300, 10), p(400, 12), p(350, 11), p(2500, 35), p(1800, 30), p(3000, 40), p(2200, 28), p(1500, 25)]
    monkeypatch.setattr(prisjamforelse, "salda_poster", lambda *a, **k: poster)
    alla = flipp.jamfor_typat("Gunnar Nylund vas", "vas")
    liten = flipp.jamfor_typat("Gunnar Nylund vas", "vas", storlek=11)
    assert alla["median"] > 1500 and liten["median"] == 350 and liten["antal"] == 3
    assert liten["storleksfiltrerat"] and "11 cm – jämfört med 3 sålda 8–14 cm höga" == liten["storlek_text"]
    # För få i samma storlek: alla storlekar, och det sägs ut.
    stor = flipp.jamfor_typat("Gunnar Nylund vas", "vas", storlek=60)
    assert not stor["storleksfiltrerat"] and "för få sålda i samma storlek" in stor["storlek_text"]
    assert stor["storlek_text"].startswith("Osäker:")
    # Okänd höjd och sålda från 10 till 40 cm: osäker. Lika stora sålda, eller platta föremål: ingen stämpel.
    assert flipp.jamfor_typat("Gunnar Nylund vas", "vas")["storlek_text"] == "Osäker: annonsen anger ingen höjd och de sålda är 10–40 cm höga"
    assert flipp.jamfor_typat("Gunnar Nylund vas", "vas", storlek=False)["storlek_text"] == ""
    monkeypatch.setattr(prisjamforelse, "salda_poster", lambda *a, **k: [p(300, 10), p(400, 12), p(350, 11)])
    assert flipp.jamfor_typat("Gunnar Nylund vas", "vas")["storlek_text"] == ""
    a = Annons(kalla="tradera", id="1", titel="Vas i chamotterat stengods Gunnar Nylund", url="u", beskrivning="Höjd 11 cm. Fint skick.")
    assert flipp.storlek_for(a, {"typ": "vas", "styck": 1}) == 11
    assert flipp.storlek_for(a, {"typ": "vas", "styck": 3}) is False
    assert flipp.storlek_for(a, {"typ": "tallrik", "styck": 1}) is False
    assert flipp.storlek_for(Annons(kalla="tradera", id="2", titel="Vas Nylund", url="u"), {"typ": "vas"}) is None


def test_tillfalliga_granser_slutar_av_sig_sjalva():
    cfg = {"max_prisjamforelser_per_korning": 120, "spar": {"flipp": {"max_bedomningar": 400}},
           "tillfalligt": {"till": "2026-11-02T12:00:00Z", "max_prisjamforelser_per_korning": 1500, "spar": {"flipp": {"max_bedomningar": 1500}}}}
    fore = {**cfg, "spar": {"flipp": dict(cfg["spar"]["flipp"])}}
    assert main.tillfalligt(fore, nu=1793000000)            # 2026-10-26 – gäller
    assert fore["max_prisjamforelser_per_korning"] == 1500 and fore["spar"]["flipp"]["max_bedomningar"] == 1500
    efter = {**cfg, "spar": {"flipp": dict(cfg["spar"]["flipp"])}}
    assert not main.tillfalligt(efter, nu=1793700000)       # efter 2 nov – gäller inte längre
    assert efter["max_prisjamforelser_per_korning"] == 120 and efter["spar"]["flipp"]["max_bedomningar"] == 400
    assert "tillfalligt" not in efter


def test_tankande_modeller_far_marginal():
    """Sonnet 5.5 tänker alltid och tänkandet räknas in i max_tokens – utan marginal blev svaret tomt."""
    assert bedomning.tanke_params("claude-haiku-4-5-20251001", 400) == {"max_tokens": 400}
    p = bedomning.tanke_params("claude-sonnet-5-5", 400)
    assert p["max_tokens"] == 400 + bedomning.TANKE_MARGINAL and p["output_config"] == {"effort": "low"}
    import flipp
    from sources import Annons
    f = flipp.forfragan([Annons(kalla="tradera", id="1", titel="Vas", url="u")], "claude-sonnet-5-5")
    assert f["max_tokens"] > 4000 and f["output_config"]["effort"] == "medium"


def test_snabb_installningar_begransar_kallor_och_budget():
    cfg = {"kallor": {"auctionet": True, "tradera": True}, "max_bedomningar_per_korning": 800, "max_fran_kon_per_korning": 300,
           "max_prisjamforelser_per_korning": 120, "spar": {"flipp": {"flipp": True, "max_bedomningar": 400}, "hemmet": {}}}
    main.snabb_installningar(cfg)
    assert cfg["kallor"] == {"auctionet": False, "bukowskis": False, "myrorna": True, "stadsmissionen": False, "tradera": True}
    assert cfg["max_bedomningar_per_korning"] == 60 and cfg["max_fran_kon_per_korning"] == 0 and cfg["max_prisjamforelser_per_korning"] == 30
    assert cfg["spar"]["flipp"]["max_bedomningar"] == 60 and cfg["batch"] is False


def test_snabb_urval_flipp_och_bevakade_ord():
    cfg = {"snabb_sokord": ["Röd Eld", "Domino"],
           "spar": {"hemmet": {"sokningar": {"M": ["persisk matta", "chesterfield"]}},
                    "samlingen": {"sokningar": {"K": ["Rorstrand Röd Eld", "Domino askfat", "Stig Lindberg Tahiti"]}},
                    "flipp": {"flipp": True, "sokningar": {"K": ["Upsala-Ekeby"]}}}}
    assert main.snabb_urval(cfg) == {("hemmet", "persisk matta"), ("hemmet", "chesterfield"), ("samlingen", "Stig Lindberg Tahiti")}
    assert main.snabb_urval({"spar": {"x": {"sokningar": {"K": ["a"]}}}}) == {("x", "a")}   # ingen lista: bara flipp


def test_flipp_identifiera_direkt_utan_batch(monkeypatch):
    """Snabbkörningen: identifieringen går som vanliga anrop (fyra åt gången), inte via batch-kön."""
    from types import SimpleNamespace as NS
    import flipp
    monkeypatch.setattr(flipp, "forbered_bilder", lambda urlar: None)
    ann = [auctionet.tolka(dict(AUCTIONET_POST, id=i, title=f"Vas {i}")) for i in range(5)]
    anrop = []

    class Klient:
        class messages:
            @staticmethod
            def create(**kw):
                anrop.append(kw)
                n = len([c for c in kw["messages"][0]["content"] if c.get("type") == "text" and c["text"].startswith("Annons")]) or 5
                svar = "[" + ", ".join(f'{{"nr": {i}, "jamforsok": "Vas {i}", "identifierat": "x", "varning": ""}}' for i in range(1, n + 1)) + "]"
                return NS(content=[NS(type="text", text=svar)], usage=None)
            class batches:
                @staticmethod
                def create(**kw): raise AssertionError("batch ska inte användas i direktläge")
    ut = flipp.identifiera(ann, "m", Klient(), storlek=2, direkt=True)
    assert len(anrop) == 3 and len(ut) == 5 and ut[ann[0].nyckel]["jamforsok"].startswith("Vas")


def test_morgonnotis_med_kort_fonster():
    """Timkörningen: bara fynd sedda inom fönstret – inte gårdagens, som redan notifierats."""
    import webbnotis as w
    nu = calendar.timegm(time.strptime("2026-11-04 10:00:00", "%Y-%m-%d %H:%M:%S"))
    poster = [{"sedd": "2026-11-04 09:50:00", "betyg": 9, "titel": "Ny"}, {"sedd": "2026-11-04 02:00:00", "betyg": 10, "titel": "Gammal"}]
    assert w.morgonnotis(poster, nu)["title"] == "2 nya toppfynd i Fyndjakt"
    assert w.morgonnotis(poster, nu, fonster=3600)["body"].endswith("Ny")
    assert w.morgonnotis(poster[1:], nu, fonster=3600) is None


def test_publicera_en_anvandare_per_anrop_och_forsoker_igen(monkeypatch):
    import smak
    anrop, svar = [], iter([500, 200, 200])
    monkeypatch.setattr(smak, "_anslutning", lambda cfg: ("https://x", "nyckel", "token"))
    monkeypatch.setattr("time.sleep", lambda s: None)

    def post(url, json=None, **kw):
        anrop.append(list(json["fynd"]))
        kod = next(svar)
        return SimpleNamespace(status_code=kod, json=lambda: 1, raise_for_status=lambda: None)
    monkeypatch.setattr(smak.requests, "post", post)
    smak.publicera({}, {"a": {"poster": []}, "b": {"poster": []}})
    assert anrop == [["a"], ["a"], ["b"]]     # en användare per anrop, och "a" försöktes igen efter 500


def test_max_pris_per_kategori():
    spar = {"max_pris": 15000, "max_pris_per_kategori": {"Soffor": 50000}}
    soffa = main.replace(auctionet.tolka(AUCTIONET_POST, "Soffor"), pris=30000)
    byra = main.replace(auctionet.tolka(AUCTIONET_POST, "Möbler"), pris=30000)
    assert main.forfiltrera(soffa, {}, spar) is None
    assert main.forfiltrera(byra, {}, spar) == "pris 30000 > 15000"
    assert main.forfiltrera(main.replace(soffa, pris=60000), {}, spar) == "pris 60000 > 50000"


def test_spar_kan_slappa_igenom_gemensamt_uteslutet_ord():
    """Rumsavdelar-spåret letar Ikea-stommar: det gemensamma ordet 'ikea' får inte fälla dess annonser,
    men gäller fortfarande för alla andra spår, och spårets egna ord gäller som vanligt."""
    cfg = {"uteslut_ord": ["ikea", "defekt"]}
    a = auctionet.tolka(AUCTIONET_POST)
    a.pris, a.titel, a.beskrivning = 150, "IKEA Billy bokhylla 80x106", ""
    assert "ikea" in main.forfiltrera(a, cfg, {})
    spar = {"uteslut_undantag": ["IKEA"], "uteslut_ord": ["202 cm"]}
    assert main.forfiltrera(a, cfg, spar) is None
    a.titel = "IKEA Billy bokhylla, defekt hylla"
    assert "defekt" in main.forfiltrera(a, cfg, spar)
    a.titel = "IKEA Billy bokhylla 80x28x202 cm"
    assert "202 cm" in main.forfiltrera(a, cfg, spar)
