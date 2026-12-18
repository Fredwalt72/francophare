#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Génère le site statique FrancoPhare à partir du classeur Google Sheets
« L'incontournable Floride - Données » (le même que l'application).

Usage : python3 generer-site.py
Ne publie RIEN : tout est écrit localement dans le dépôt. Aucun git push ici.

Onglets lus : REPERTOIRE, Evenements, Vendre, Louer, Groupes, Journaux, Config
(Config = bandeau défilant + message d'accueil, les mêmes clés que l'app).
Pages produites :
  index.html               répertoire (recherche + filtres catégorie / ville)
  entreprises/<slug>.html  une page par entreprise (309)
  categories/<slug>.html   une page par catégorie (15)
  villes/<slug>.html       une page par ville
  services/<slug>.html     pages ville x service (3 fiches et + seulement)
  questions-frequentes.html questions-réponses (FAQPage)
  carte.html               carte interactive Leaflet + filtre par rayon
  evenements.html          événements à venir seulement
  immobilier.html          annonces Vendre + Louer
  immobilier/<slug>.html   une page par annonce
  sitemap.xml, robots.txt, styles.css
"""
import hashlib
import json
import re
import subprocess
import unicodedata
from urllib.parse import quote
from datetime import date
from pathlib import Path

SHEET_ID = "1anKxmh6ZXybe7yN3Zo3MiL6XtU6YTjcGFr7nrcXB6GA"
BASE_URL = "https://francophare.com"
FB_URL = "https://www.facebook.com/1511412032058088"
PLAY_URL = "https://play.google.com/store/apps/details?id=com.waltzingtech.francophare"
APPSTORE_URL = "https://apps.apple.com/ca/app/francophare/id6844812009"

# Titres en langage client (phase 2 SEO, 2026-12-17) : catégorie du classeur
# -> (titre de la page catégorie, libellé métier pour les titres de fiches).
# Les URL des catégories ne changent pas (slug de la catégorie d'origine).
CAT_CLIENT = {
    "ANIMAUX": ("Services pour animaux francophones en Floride", "services pour animaux"),
    "AUTOMOBILE": ("Garages et automobile francophones en Floride", "garage et automobile"),
    "BEAUTÉ": ("Beauté et coiffure francophones en Floride", "beauté et coiffure"),
    "CONSTRUCTION & RÉNOVATION": ("Construction et rénovation francophones en Floride", "construction et rénovation"),
    "DIVERS": ("Services divers francophones en Floride", "services divers"),
    "ENTRETIEN": ("Nettoyage et entretien francophones en Floride", "nettoyage et entretien"),
    "HÉBERGEMENT": ("Hébergement francophone en Floride", "hébergement"),
    "IMMOBILIER": ("Courtiers immobiliers francophones en Floride", "courtier immobilier"),
    "LOISIRS": ("Loisirs et activités francophones en Floride", "loisirs et activités"),
    "MAISON": ("Maison et décoration francophones en Floride", "maison et décoration"),
    "MÉDIAS": ("Médias francophones en Floride", "média francophone"),
    "RESTAURATION": ("Restaurants francophones en Floride", "restaurant"),
    "SANTÉ": ("Dentistes et santé francophones en Floride", "santé"),
    "SERVICES FINANCIERS & JURIDIQUES": ("Avocats, comptables et services financiers francophones en Floride", "services financiers et juridiques"),
    "TRANSPORT": ("Location et transport francophones en Floride", "location et transport"),
    "TRANSPORTS & VR": ("Transport de véhicules et VR francophones en Floride", "transport de véhicules et VR"),
    "VOYAGES": ("Agences de voyages francophones en Floride", "agence de voyages"),
}

def cat_client(categorie):
    """(titre client, libellé fiche) ; repli générique si catégorie nouvelle."""
    return CAT_CLIENT.get((categorie or "").strip().upper(),
                          (f"{categorie} francophones en Floride",
                           (categorie or "").strip().lower()))

# Libellés pluriels pour les pages ville x service (phase 3 SEO,
# 2026-12-17) : catégorie -> (libellé pluriel, accord de « francophone »).
CAT_VILLE = {
    "ANIMAUX": ("Services pour animaux", "francophones"),
    "AUTOMOBILE": ("Garages et automobile", "francophones"),
    "BEAUTÉ": ("Beauté et coiffure", "francophones"),
    "CONSTRUCTION & RÉNOVATION": ("Construction et rénovation", "francophones"),
    "DIVERS": ("Services divers", "francophones"),
    "ENTRETIEN": ("Nettoyage et entretien", "francophones"),
    "HÉBERGEMENT": ("Hébergement", "francophone"),
    "IMMOBILIER": ("Courtiers immobiliers", "francophones"),
    "LOISIRS": ("Loisirs et activités", "francophones"),
    "MAISON": ("Maison et décoration", "francophones"),
    "MÉDIAS": ("Médias", "francophones"),
    "RESTAURATION": ("Restaurants", "francophones"),
    "SANTÉ": ("Dentistes et santé", "francophones"),
    "SERVICES FINANCIERS & JURIDIQUES": ("Avocats, comptables et services financiers", "francophones"),
    "TRANSPORT": ("Location et transport", "francophones"),
    "TRANSPORTS & VR": ("Transport de véhicules et VR", "francophones"),
    "VOYAGES": ("Agences de voyages", "francophones"),
}

def cat_ville(categorie):
    """(libellé pluriel, accord) ; repli générique si catégorie nouvelle."""
    return CAT_VILLE.get((categorie or "").strip().upper(),
                         ((categorie or "").strip().capitalize(), "francophones"))

def est_francophone(langue):
    """Vrai seulement si la langue française est confirmée dans les données."""
    l = (langue or "").strip().lower()
    return l in ("fr", "français", "francais") or l.startswith(("fr/", "fr,", "fr "))

def json_ld_html(donnees):
    """Bloc JSON-LD schema.org, échappé pour ne jamais casser le <script>."""
    if not donnees:
        return ""
    texte = json.dumps(donnees, ensure_ascii=False).replace("</", "<\\/")
    return f'<script type="application/ld+json">{texte}</script>\n'
CONTACT = "contact@francophare.com"
ROOT = Path(__file__).resolve().parent
TODAY = date.today()
CLI = "/opt/hatch/bin/hatch_gws_cli"

# ---------------------------------------------------------------- données
def lire_onglet(nom):
    out = subprocess.run(
        [CLI, "sheets", "+read", "--spreadsheet", SHEET_ID,
         "--range", nom, "--format", "json"],
        capture_output=True, text=True, check=True)
    vals = json.loads(out.stdout).get("values", [])
    if not vals:
        return [], []
    entetes = vals[0]
    lignes = []
    for r in vals[1:]:
        r = list(r) + [""] * (len(entetes) - len(r))
        lignes.append(dict(zip(entetes, r)))
    return entetes, lignes

# ---------------------------------------------------------------- utilitaires
def slugifier(texte):
    t = unicodedata.normalize("NFKD", texte or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t or "sans-nom"

class Slugs:
    def __init__(self):
        self.vus = set()
    def unique(self, base):
        s = slugifier(base)
        if s not in self.vus:
            self.vus.add(s)
            return s
        i = 2
        while f"{s}-{i}" in self.vus:
            i += 1
        s = f"{s}-{i}"
        self.vus.add(s)
        return s

def ech(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") \
        .replace('"', "&quot;")

def tel_masque(tel):
    """Numéro encodé base64, révélé au clic par JS (anti-robots)."""
    import base64
    return base64.b64encode((tel or "").encode()).decode()

def courriel_masque(courriel):
    """Courriel encodé base64, révélé au clic par JS (anti-robots)."""
    import base64
    return base64.b64encode((courriel or "").encode()).decode()

def tel_href(tel):
    chiffres = re.sub(r"\D", "", tel or "")
    if not chiffres:
        return ""
    if len(chiffres) == 10:
        chiffres = "1" + chiffres
    return "tel:+" + chiffres

def site_href(url):
    u = (url or "").strip()
    if not u:
        return ""
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    return u

def date_fr(jj_mm_aaaa):
    try:
        j, m, a = map(int, jj_mm_aaaa.split("/"))
        d = date(a, m, j)
    except Exception:
        return jj_mm_aaaa
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
            "août", "septembre", "octobre", "novembre", "décembre"]
    jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    return f"{jours[d.weekday()]} {d.day} {mois[d.month - 1]} {d.year}"

def parse_date(jj_mm_aaaa):
    try:
        j, m, a = map(int, jj_mm_aaaa.split("/"))
        return date(a, m, j)
    except Exception:
        return None

def prix_fmt(prix, unite):
    p = (prix or "").strip()
    if not p:
        return ""
    try:
        n = int(float(p))
        p = f"{n:,}".replace(",", " ")
    except ValueError:
        pass
    lib = {"vente": "", "mois": " / mois", "semaine": " / semaine",
           "nuit": " / nuit"}.get((unite or "").strip().lower(), "")
    return f"{p} $ US{lib}"

# ---------------------------------------------------------------- gabarit
CSS = """/* FrancoPhare — pétrole #0A5C6E / soleil #E8A33D. Mobile d'abord, vanilla. */
:root{--petrole:#0A5C6E;--petrole-fonce:#07424F;--soleil:#E8A33D;--fond:#f7f5f0;
--texte:#1c2b2e;--muted:#5a6b6e;--bord:#e2ddd2;--blanc:#fff}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
background:var(--fond);color:var(--texte);line-height:1.55}
a{color:var(--petrole)}
header.site{background:var(--petrole);color:#fff;padding:14px 16px}
header.site .barre{max-width:1060px;margin:0 auto;display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header.site a.logo{color:#fff;text-decoration:none;font-size:1.35rem;font-weight:800;letter-spacing:.5px}
header.site a.logo span{color:var(--soleil)}
header.site nav{margin-left:auto;display:flex;gap:4px;flex-wrap:wrap}
header.site nav a{color:#fff;text-decoration:none;font-weight:600;padding:6px 10px;border-radius:8px;font-size:.95rem}
header.site nav a:hover,header.site nav a.actif{background:rgba(255,255,255,.15)}
.bandeau-app{background:var(--petrole);color:#eaf4f6}
.bandeau-app .int{max-width:1060px;margin:0 auto;padding:8px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.bandeau-app p{flex:1;min-width:240px;font-size:.92rem}
.bandeau-app strong{color:var(--soleil);font-size:.92rem}
.bandeau-app .btn{background:transparent;border:1.5px solid #fff;color:#fff;padding:6px 12px;font-size:.88rem}
.bandeau-app .btns{display:flex;gap:10px;flex-wrap:wrap}
.btn{display:inline-block;background:var(--petrole);color:#fff;padding:10px 16px;border-radius:8px;
text-decoration:none;font-weight:700;font-size:.95rem}
.btn.soleil{background:#fff;color:var(--petrole-fonce)}
.btn.secondaire{background:#fff;color:var(--petrole);border:2px solid var(--petrole)}
.hero{text-align:center;padding:26px 0 6px}
.hero img{height:92px;width:auto}
.hero h1{font-size:1.9rem;margin:8px 0 4px}
.hero .accroche{color:var(--muted);max-width:560px;margin:0 auto 16px}
.recherche-accueil{display:flex;gap:8px;max-width:560px;margin:0 auto}
.recherche-accueil input{flex:1;font:inherit;padding:12px;border:1px solid var(--bord);border-radius:8px;min-width:0}
.sections{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin:18px 0}
.carte-section{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:16px 14px;text-decoration:none;color:var(--texte);display:block}
.carte-section h3{color:var(--petrole-fonce);font-size:1.05rem;margin-bottom:2px}
.carte-section p{color:var(--muted);font-size:.9rem}
.vedette-zone{background:#fff;border:1px solid var(--bord);border-radius:12px;overflow:hidden;text-decoration:none;color:var(--texte);display:block;transition:opacity .5s}
.vedette-zone img{width:100%;height:210px;object-fit:cover;display:block}
.vedette-zone .txt{padding:12px 16px}
.vedette-zone .txt h3{color:var(--petrole-fonce)}
.meteo-ligne{margin-top:14px;color:#fff;font-weight:600;text-shadow:0 1px 6px rgba(0,0,0,.55)}
.meteo-ligne a{color:#fff;text-decoration:none}
.meteo-bande{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:14px 16px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.meteo-bande .temp{font-size:2rem;font-weight:800;color:var(--petrole-fonce)}
.meteo-jours{display:flex;gap:16px;flex-wrap:wrap}
.meteo-jours div{text-align:center}
.meteo-jours .j{color:var(--muted);font-size:.85rem}
.sans-photo{width:100%;height:150px;border-radius:8px;margin-bottom:10px;background:var(--petrole);color:var(--soleil);display:flex;align-items:center;justify-content:center;font-size:2rem;font-weight:800;letter-spacing:1px}
.cats-boutons{display:flex;gap:8px;flex-wrap:wrap;margin:4px 0 12px}
.cats-boutons button{font:inherit;font-weight:600;padding:9px 14px;border-radius:999px;border:2px solid var(--petrole);background:#fff;color:var(--petrole);cursor:pointer}
.cats-boutons button.actif{background:var(--petrole);color:#fff}
.cats-boutons button .n{opacity:.7;font-size:.85em}
main{max-width:1060px;margin:0 auto;padding:24px 16px 56px}
h1{color:var(--petrole-fonce);font-size:1.6rem;margin-bottom:6px}
h2{color:var(--petrole);font-size:1.2rem;margin:28px 0 10px}
.sous-titre{color:var(--muted);margin-bottom:18px}
.filtres{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0}
.filtres input,.filtres select{font:inherit;padding:10px 12px;border:1px solid var(--bord);
border-radius:8px;background:#fff;min-width:0}
.filtres input[type=search]{flex:1;min-width:200px}
.compteur{color:var(--muted);font-size:.95rem;margin:6px 0 14px}
.grille{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.carte{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:16px 18px;
text-decoration:none;color:inherit;display:block}
.carte:hover{border-color:var(--petrole)}
.carte h3{color:var(--petrole-fonce);font-size:1.08rem;line-height:1.3}
.carte .cat{color:var(--soleil);font-weight:700;font-size:.82rem;text-transform:uppercase;letter-spacing:.4px}
.carte .ville{color:var(--muted);font-size:.95rem}
.carte .note{font-size:.95rem;margin-top:6px}
.carte img{width:100%;height:150px;object-fit:contain;background:#fff;border-radius:8px;margin-bottom:10px}
.hero-photo{position:relative;border-radius:12px;overflow:hidden;margin:6px 0 4px;min-height:480px;display:flex}
.hero-photo>img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.hero-texte{position:relative;flex:1;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;padding:26px 16px;background:linear-gradient(rgba(6,54,66,.05),rgba(6,54,66,.45));color:#fff}
.hero-texte h1{color:#fff;font-size:2rem;margin:0 0 8px;text-shadow:0 2px 10px rgba(0,0,0,.5)}
.hero-texte .sous{background:rgba(6,54,66,.72);border-radius:10px;padding:8px 14px;max-width:560px}
.hero-recherche{background:#fff;border-radius:14px;padding:10px;display:flex;gap:8px;flex-wrap:wrap;width:min(680px,100%);margin-top:16px;box-shadow:0 4px 18px rgba(0,0,0,.25)}
.hero-recherche input[type=search]{flex:2;min-width:150px;font:inherit;padding:11px 12px;border:1px solid var(--bord);border-radius:8px}
.hero-recherche select{flex:1;min-width:130px;font:inherit;padding:11px 12px;border:1px solid var(--bord);border-radius:8px;background:#fff}
.hero-texte .carte-banniere{margin-top:16px;text-align:left;background:rgba(10,92,110,.72);border:1px solid rgba(255,255,255,.35);backdrop-filter:blur(3px)}
.hero-chips{display:flex;gap:8px;flex-wrap:wrap;justify-content:center;margin-top:14px}
.hero-chips a{background:#fff;color:var(--petrole-fonce);text-decoration:none;font-weight:600;padding:8px 13px;border-radius:999px;box-shadow:0 2px 8px rgba(0,0,0,.18)}
.hero-chips a .n{background:var(--petrole);color:#fff;border-radius:999px;padding:1px 8px;margin-left:5px;font-size:.85em}
.grille-app{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
@media (max-width:640px){.tuile-app{padding:10px 4px}.tuile-app .ic{width:42px;height:42px;font-size:21px}.tuile-app .lb{font-size:.8rem}}
.defile{display:flex;gap:14px;overflow-x:auto;padding-bottom:10px;scroll-snap-type:x mandatory}
.defile .carte{flex:0 0 270px;scroll-snap-align:start}
.tuile-app{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:16px 8px;text-align:center;text-decoration:none;color:var(--texte);display:block;box-shadow:0 1px 3px rgba(7,65,79,.08)}
.tuile-app .ic{display:flex;align-items:center;justify-content:center;width:52px;height:52px;border-radius:14px;background:#E1EEF0;font-size:26px;margin:0 auto 6px}
.tuile-app .lb{font-weight:600;font-size:.95rem}
.carte-banniere{display:block;background:var(--petrole);color:#fff;text-decoration:none;border-radius:12px;padding:18px;margin:14px 0 4px}
.carte-banniere .cb-titre{display:block;font-size:1.25rem;font-weight:800;margin-bottom:4px}
.carte-banniere .cb-texte{display:block;opacity:.92}
.carte-banniere .cb-cta{display:inline-block;margin-top:10px;background:var(--soleil);color:var(--petrole-fonce);font-weight:700;padding:8px 14px;border-radius:8px}
.badge{display:inline-block;background:var(--petrole);color:#fff;font-size:.8rem;font-weight:700;
padding:2px 8px;border-radius:20px;margin-left:6px;vertical-align:middle}
.badge.verifie{background:#2e7d32}
.badge.pionnier{background:#E8A33D;color:#3a2703}
.badge.pionnier img{width:14px;height:14px;vertical-align:-2px;margin-right:3px}
.fiche{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:22px}
.fiche .cat{color:var(--soleil);font-weight:700;font-size:.85rem;text-transform:uppercase;letter-spacing:.4px}
.fiche h1{margin-top:4px}
.fiche img.hero{width:100%;max-height:320px;object-fit:contain;border-radius:10px;margin:14px 0}
.fiche dl{display:grid;grid-template-columns:130px 1fr;gap:6px 14px;margin:16px 0}
.fiche dt{color:var(--muted);font-size:.92rem}
.fiche dd{overflow-wrap:anywhere}
.fiche .desc{margin:14px 0;white-space:pre-line}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}
.galerie{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-top:14px}
.galerie img{width:100%;height:130px;object-fit:contain;background:#fff;border-radius:8px}
.liste-liens{list-style:none}
.liste-liens li{margin:8px 0}
.liste-liens a{font-weight:600}
.pilules{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 4px}
.pilules a{background:#fff;border:1px solid var(--bord);border-radius:20px;padding:6px 12px;
text-decoration:none;color:var(--petrole);font-weight:600;font-size:.92rem}
.pilules a:hover{border-color:var(--petrole)}
.qr-reponse{margin-bottom:6px}
.qr-liens{margin-bottom:14px}
#carte{height:70vh;min-height:420px;border-radius:12px;border:1px solid var(--bord);z-index:0}
.evt-date{color:var(--petrole);font-weight:700}
footer{background:var(--petrole-fonce);color:#fff;padding:28px 16px;text-align:center;font-size:.92rem}
footer a{color:var(--soleil)}
footer p{margin-top:6px}
@media (max-width:560px){.fiche dl{grid-template-columns:1fr;gap:0}.fiche dt{margin-top:8px}}
.bandeau-defilant{background:var(--soleil);color:#20303a;overflow:hidden;white-space:nowrap}
.bandeau-defilant .piste{display:inline-flex;gap:56px;padding:6px 0;animation:defile 30s linear infinite;will-change:transform}
.bandeau-defilant .seg{display:inline-flex;align-items:center;gap:8px;font-size:.92rem;font-weight:600}
.bandeau-defilant .seg img{width:28px;height:28px;border-radius:6px;object-fit:cover}
@keyframes defile{from{transform:translateX(0)}to{transform:translateX(-50%)}}
.accueil-plein{position:fixed;inset:0;background:rgba(8,42,54,.74);display:flex;align-items:center;justify-content:center;z-index:60;padding:18px}
.accueil-plein[hidden]{display:none}
.accueil-plein .carte{background:#fff;color:#20303a;max-width:520px;border-radius:14px;padding:26px 24px;text-align:center;box-shadow:0 12px 40px rgba(0,0,0,.3)}
.accueil-plein .carte p{font-size:1.05rem;line-height:1.55}
.accueil-plein .carte button{margin-top:16px;background:var(--petrole);color:#fff;border:0;border-radius:8px;padding:10px 24px;font-size:1rem;cursor:pointer}
.consentement{position:fixed;left:12px;right:12px;bottom:12px;z-index:70;background:#fff;color:var(--texte);border:1px solid var(--bord);border-radius:12px;box-shadow:0 8px 30px rgba(8,42,54,.28);padding:16px;max-width:640px;margin:0 auto}
.consentement[hidden]{display:none}
.consentement p{font-size:.95rem;margin-bottom:12px}
.consentement .btns{display:flex;gap:10px;flex-wrap:wrap}
.consentement button{font:inherit;font-weight:700;padding:10px 20px;border-radius:8px;cursor:pointer}
.consentement .accepter{background:var(--petrole);color:#fff;border:2px solid var(--petrole)}
.compte-zone{max-width:560px;margin:0 auto}
.compte-carte{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:22px;margin:16px 0;box-shadow:0 1px 3px rgba(7,65,79,.08)}
.compte-carte h2{margin-top:0}
.compte-carte label{display:block;font-weight:600;margin:14px 0 6px}
.compte-carte input{width:100%;font:inherit;padding:12px;border:1px solid var(--bord);border-radius:8px;background:#fff}
.compte-carte input:focus{outline:2px solid var(--petrole);outline-offset:1px}
.compte-carte .btn{width:100%;border:0;cursor:pointer;text-align:center;margin-top:16px;font-size:1rem}
.compte-carte .btn[disabled]{opacity:.6;cursor:wait}
.compte-carte .btn.google{background:#fff;color:var(--texte);border:2px solid var(--bord)}
.compte-carte .btn.deconnexion{background:#fff;color:#B3261E;border:2px solid #B3261E}
.compte-erreur{color:#B3261E;font-weight:600;margin-top:12px}
.compte-succes{color:#1B5E20;font-weight:600;margin-top:12px}
.compte-note{color:var(--muted);font-size:.92rem;margin-top:12px}
.compte-lien{background:none;border:0;color:var(--petrole);font:inherit;font-weight:600;cursor:pointer;padding:0;margin-top:12px;text-decoration:underline}
.compte-infos{margin:14px 0}
.compte-infos dt{color:var(--muted);font-size:.92rem;margin-top:10px}
.compte-infos dd{font-weight:600;overflow-wrap:anywhere}
.consentement .refuser{background:#fff;color:var(--petrole);border:2px solid var(--petrole)}
"""

CSS_V = hashlib.md5(CSS.encode("utf-8")).hexdigest()[:8]

# Bandeau défilant et message d'accueil : alimentés par l'onglet Config du
# classeur, exactement comme l'application (annexion site <-> app, 2026-12-03).
BANDEAU_HTML = ""
ACCUEIL_HTML = ""

# Consentement mesure d'audience (2026-12-16) : Google Analytics ne se
# charge qu'après acceptation explicite ; refus possible, choix mémorisé
# dans le navigateur (localStorage), modifiable via le lien du pied de page.
CONSENTEMENT_HTML = """<div class="consentement" id="consentement-analytics" role="dialog" aria-label="Consentement à la mesure d'audience" hidden>
<p><strong>Mesure d'audience.</strong> Nous aimerions mesurer la fréquentation de francophare.com avec Google Analytics pour améliorer le site. Rien n'est chargé sans votre accord, et refuser ne change rien à votre visite. <a href="https://fredwalt72.github.io/politiques-confidentialite/incontournable-floride.html">Politique de confidentialité</a></p>
<div class="btns"><button type="button" class="accepter" id="consentement-accepter">Accepter</button><button type="button" class="refuser" id="consentement-refuser">Refuser</button></div>
</div>
<script>
(function(){
  var CLE='fp_consentement_analytics';
  function chargerGA(){
    if(window.__fpGA)return; window.__fpGA=true;
    var s=document.createElement('script'); s.async=true;
    s.src='https://www.googletagmanager.com/gtag/js?id=G-VNRCF1794F';
    document.head.appendChild(s);
    window.dataLayer=window.dataLayer||[];
    function gtag(){dataLayer.push(arguments);} window.gtag=gtag;
    gtag('js',new Date()); gtag('config','G-VNRCF1794F');
  }
  var modifier=document.getElementById('consentement-modifier');
  if(modifier){modifier.addEventListener('click',function(ev){
    ev.preventDefault();
    try{localStorage.removeItem(CLE);}catch(e){}
    location.reload();
  });}
  var choix=null;
  try{choix=localStorage.getItem(CLE);}catch(e){}
  if(choix==='accepte'){chargerGA();return;}
  if(choix==='refuse'){return;}
  var b=document.getElementById('consentement-analytics');
  if(!b)return;
  b.hidden=false;
  document.getElementById('consentement-accepter').addEventListener('click',function(){
    try{localStorage.setItem(CLE,'accepte');}catch(e){}
    b.hidden=true; chargerGA();
  });
  document.getElementById('consentement-refuser').addEventListener('click',function(){
    try{localStorage.setItem(CLE,'refuse');}catch(e){}
    b.hidden=true;
  });
})();
</script>
"""


def construire_bandeau(config):
    """Segments du bandeau : MessageAccueil (maison) d'abord, puis chaque ligne
    de BandeauCommanditaires (« url https de la photo | texte » : la photo
    défile AVEC le texte ; ligne sans « | » ou URL non https = texte seul)."""
    segments = []
    maison = (config.get("MessageAccueil") or "").strip()
    if maison:
        segments.append((None, maison))
    for ligne in (config.get("BandeauCommanditaires") or "").splitlines():
        ligne = ligne.strip()
        if not ligne:
            continue
        if "|" in ligne:
            url, texte = ligne.split("|", 1)
            url, texte = url.strip(), texte.strip()
            if not texte:
                continue
            segments.append((url if url.startswith("https://") else None, texte))
        else:
            segments.append((None, ligne))
    if not segments:
        return ""

    def seg_html(seg):
        url, texte = seg
        img = f'<img src="{ech(url)}" alt="">' if url else ""
        return f'<span class="seg">{img}{ech(texte)}</span>'

    piste = "".join(seg_html(s) for s in segments)
    total = sum(len(t) for _, t in segments)
    duree = max(12, int(total * 0.28))
    return (f'<div class="bandeau-defilant"><div class="piste" '
            f'style="animation-duration:{duree}s">{piste}{piste}</div></div>')


def construire_accueil(config):
    """Message d'accueil (MessagePleinEcran) montré à l'entrée de la page
    d'accueil du site, une fois par session, comme à l'ouverture de l'app."""
    texte = (config.get("MessagePleinEcran") or "").strip()
    if not texte:
        return ""
    bouton = (config.get("BoutonPleinEcran") or "").strip() or "Entrer"
    return f"""<div class="accueil-plein" id="accueilPlein" hidden>
<div class="carte"><p>{ech(texte)}</p>
<button type="button" id="accueilPleinBtn">{ech(bouton)}</button></div></div>
<script>
try{{
if(!sessionStorage.getItem("fp_accueil_vu")){{
var a=document.getElementById("accueilPlein");a.hidden=false;
document.getElementById("accueilPleinBtn").addEventListener("click",function(){{
a.hidden=true;sessionStorage.setItem("fp_accueil_vu","1");}});
}}
}}catch(e){{}}
</script>"""


def page(titre, description, contenu, actif="", og_image="", json_ld=None):
    if not og_image:
        og_image = f"{BASE_URL}/partage.jpg"
    og = f'<meta property="og:image" content="{ech(og_image)}">\n'
    if og_image.endswith("partage.jpg"):
        og += ('<meta property="og:image:width" content="1200">\n'
               '<meta property="og:image:height" content="630">\n')
    og += '<meta name="twitter:card" content="summary_large_image">\n'
    boutiques = ""
    if actif == "accueil":
        boutiques = (f'<a class="btn" href="{APPSTORE_URL}" rel="noopener" target="_blank">App Store</a>'
                     f'<a class="btn" href="{PLAY_URL}" rel="noopener" target="_blank">Google Play</a>')
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="google-site-verification" content="URjCmkDyg9MGxMceFw8322qrsv_4mtht525sZOHmqGw">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" type="image/png" href="/logo.png">
<title>{ech(titre)}</title>
<meta name="description" content="{ech(description)}">
<meta property="og:title" content="{ech(titre)}">
<meta property="og:description" content="{ech(description)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="FrancoPhare">
{og}{json_ld_html(json_ld)}<link rel="stylesheet" href="/styles.css?v={CSS_V}">
<!-- Google Analytics (GA4) : chargé seulement après consentement,
     voir CONSENTEMENT_HTML en bas de page (2026-12-16). -->
</head>
<body>
<header class="site"><div class="barre">
<a class="logo" href="/">Franco<span>Phare</span></a>
<nav>
<a href="/" class="{'actif' if actif=='accueil' else ''}">Accueil</a>
<a href="/repertoire.html" class="{'actif' if actif=='repertoire' else ''}">Répertoire</a>
<a href="/carte.html" class="{'actif' if actif=='carte' else ''}">Carte</a>
<a href="/evenements.html" class="{'actif' if actif=='evenements' else ''}">Événements</a>
<a href="/immobilier.html" class="{'actif' if actif=='immobilier' else ''}">Immobilier</a>
<a href="/meteo.html" class="{'actif' if actif=='meteo' else ''}">Météo</a>
<a href="/groupes.html" class="{'actif' if actif=='groupes' else ''}">Groupes</a>
<a href="/journaux.html" class="{'actif' if actif=='journaux' else ''}">Journaux</a>
<a href="/compte.html" class="{'actif' if actif=='compte' else ''}">Compte</a>
</nav></div></header>
{BANDEAU_HTML}<div class="bandeau-app"><div class="int">
<p><strong>Disponible sur l'App Store et Google Play.</strong> Créez votre compte sur le site ou dans l'application FrancoPhare : c'est le même compte.</p>
<div class="btns">{boutiques}<a class="btn" href="{FB_URL}">Suivre FrancoPhare sur Facebook</a></div>
</div></div>
<main>
{contenu}
</main>
<footer>
<p><a href="/questions-frequentes.html">Questions fréquentes</a> · <a href="/suppression-compte.html">Supprimer votre compte FrancoPhare</a> · <a href="https://fredwalt72.github.io/politiques-confidentialite/incontournable-floride.html">Politique de confidentialité</a> · <a href="#" id="consentement-modifier">Modifier mon choix de mesure d'audience</a></p>
<p>Une question, un commerce à proposer ? <a href="mailto:{CONTACT}">{CONTACT}</a></p>
<p>FrancoPhare est une application de <a href="https://fredwalt72.github.io/">Waltzing Technologie</a>, Roberval, Québec, Canada.</p>
</footer>
{ACCUEIL_HTML}<script>
document.querySelectorAll('.tel-masque').forEach(function(a){{
  a.addEventListener('click',function(ev){{
    ev.preventDefault();
    var t=atob(a.dataset.t);
    var chiffres=t.replace(/\D/g,'');
    if(chiffres.length===10)chiffres='1'+chiffres;
    a.textContent=t;
    a.href='tel:+'+chiffres;
    a.classList.remove('tel-masque');
  }},{{once:true}});
}});
document.querySelectorAll('.courriel-masque').forEach(function(a){{
  a.addEventListener('click',function(ev){{
    ev.preventDefault();
    var c=atob(a.dataset.c);
    a.textContent=c;
    a.href='mailto:'+c;
    a.classList.remove('courriel-masque');
  }},{{once:true}});
}});
</script>
{CONSENTEMENT_HTML}</body>
</html>
"""

FICHIERS_ECRITS = set()

def ecrire(chemin, texte):
    FICHIERS_ECRITS.add(Path(chemin).as_posix())
    chemin = ROOT / chemin
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")

def nettoyer_orphelines():
    """Supprime les pages générées renommées/supprimées : dans les dossiers
    entièrement produits par ce générateur, toute page .html non réécrite
    pendant cette génération est une orpheline (ancienne fiche, annonce
    retirée, ville disparue) et ne doit pas rester publiée."""
    supprimees = []
    for dossier in ("entreprises", "categories", "villes", "immobilier", "services"):
        for fichier in sorted((ROOT / dossier).glob("*.html")):
            relatif = fichier.relative_to(ROOT).as_posix()
            if relatif not in FICHIERS_ECRITS:
                fichier.unlink()
                supprimees.append(relatif)
    return supprimees

def initiales(nom):
    mots = [w for w in re.split(r"\s+", nom or "") if w and w[0].isalpha()]
    if not mots:
        return "F"
    return (mots[0][0] + (mots[1][0] if len(mots) > 1 else "")).upper()

def visuel(img, nom):
    if img:
        return f'<img src="{ech(img)}" alt="" loading="lazy">'
    return f'<span class="sans-photo">{ech(initiales(nom))}</span>'

def carte_entreprise(e):
    img = visuel(e.get("image"), e["nom"])
    note = f'<p class="note">{ech(e["note"])}</p>' if e.get("note") else ""
    verifie = ' <span class="badge verifie">✓ Vérifié</span>' if e.get("verifie") else ""
    pionnier = ' <span class="badge pionnier"><img src="/badge-pionnier.png" alt="">Pionnier</span>' if e.get("pionnier") else ""
    return (f'<a class="carte" href="/entreprises/{e["slug"]}.html">{img}'
            f'<span class="cat">{ech(e["categorie"])}</span>'
            f'<h3>{ech(e["nom"])}{verifie}{pionnier}</h3>'
            f'<p class="ville">{ech(e["ville"])}</p>{note}</a>')

def liens_entreprise(e):
    out = []
    if e.get("tel"):
        out.append(f'<a class="btn tel-masque" href="#" data-t="{tel_masque(e["tel"])}">Appeler</a>')
    if e.get("site"):
        out.append(f'<a class="btn secondaire" href="{ech(site_href(e["site"]))}" rel="noopener" target="_blank">Site web</a>')
    if e.get("courriel"):
        out.append(f'<a class="btn secondaire courriel-masque" href="#" data-c="{courriel_masque(e["courriel"])}">Afficher le courriel</a>')
    # Avis Google : SEULEMENT si le propriétaire a fourni son lien. Jamais de repli recherche.
    if e.get("lien_google"):
        out.append(f'<a class="btn secondaire" href="{ech(e["lien_google"])}" rel="noopener" target="_blank">Avis Google</a>')
    if e.get("lat") and e.get("lng"):
        out.append(f'<a class="btn secondaire" href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(e["lat"])},{ech(e["lng"])}" rel="noopener" target="_blank">Itinéraire</a>')
    elif e.get("adresse"):
        out.append(f'<a class="btn secondaire" href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(e["adresse"])}" rel="noopener" target="_blank">Itinéraire</a>')
    return "".join(out)

# ---------------------------------------------------------------- compte
# Phase 1 « site full fonctionnel » (2026-12-18) : compte et connexion sur
# le site, MÊME compte Firebase que l'application (projet
# incontournable-floride). Config publique seulement (identifiants du
# projet, pas des secrets) ; la protection est dans les règles Firestore :
# chacun ne lit/écrit que son propre users/{uid}. Profil créé avec
# EXACTEMENT les mêmes champs que l'app (src/lib/compte.js, assurerProfil) :
# prenom, role 'particulier', cree (ISO), pionnier (fenêtre 1re année).
# Messages d'erreur génériques : on ne révèle jamais si un courriel existe.
FIREBASE_CONFIG_JS = """{
  apiKey: "AIzaSyD_aRDN-rxXRgBkNvriWKWGS6nzMlYLnBA",
  authDomain: "incontournable-floride.firebaseapp.com",
  projectId: "incontournable-floride",
  storageBucket: "incontournable-floride.firebasestorage.app",
  messagingSenderId: "602820021893",
  appId: "1:602820021893:web:b34b165213e96f307c23ec"
}"""

def construire_compte():
    return """<div class="compte-zone">
<h1>Mon compte FrancoPhare</h1>
<p class="sous-titre">Le même compte que dans l'application : créé ici, il fonctionne dans l'application, et inversement.</p>
<div id="compte-chargement" class="compte-carte"><p>Un instant…</p></div>

<div id="compte-connecte" class="compte-carte" hidden>
<h2 id="compte-bonjour">Bonjour</h2>
<dl class="compte-infos">
<dt>Courriel</dt><dd id="compte-courriel"></dd>
<dt>Type de compte</dt><dd id="compte-role"></dd>
<dt id="compte-statut-titre" hidden>Statut entreprise</dt><dd id="compte-statut" hidden></dd>
<dt>Membre</dt><dd id="compte-pionnier"></dd>
</dl>
<p class="compte-note">La gestion de votre fiche d'entreprise et de vos annonces arrive bientôt sur le site. En attendant, elle se fait dans l'application FrancoPhare, avec ce même compte.</p>
<button type="button" class="btn deconnexion" id="compte-deconnexion">Se déconnecter</button>
<p class="compte-erreur" id="compte-erreur-connecte" role="alert" hidden></p>
</div>

<div id="compte-deconnecte" hidden>
<div class="compte-carte">
<h2>🔑 Se connecter</h2>
<button type="button" class="btn google" id="compte-google">Continuer avec Google</button>
<form id="form-connexion" novalidate>
<label for="connexion-courriel">Courriel</label>
<input id="connexion-courriel" name="courriel" type="email" autocomplete="email" required>
<label for="connexion-mdp">Mot de passe</label>
<input id="connexion-mdp" name="motdepasse" type="password" autocomplete="current-password" required>
<button type="submit" class="btn" id="connexion-bouton">Se connecter</button>
</form>
<button type="button" class="compte-lien" id="compte-oublie">Mot de passe oublié ?</button>
<p class="compte-erreur" id="connexion-erreur" role="alert" hidden></p>
<p class="compte-succes" id="connexion-succes" role="status" hidden></p>
</div>

<div class="compte-carte">
<h2>🆕 Créer un compte</h2>
<form id="form-inscription" novalidate>
<label for="inscription-prenom">Prénom</label>
<input id="inscription-prenom" name="prenom" type="text" autocomplete="given-name" maxlength="200">
<label for="inscription-courriel">Courriel</label>
<input id="inscription-courriel" name="courriel" type="email" autocomplete="email" required>
<label for="inscription-mdp">Mot de passe (6 caractères minimum)</label>
<input id="inscription-mdp" name="motdepasse" type="password" autocomplete="new-password" required minlength="6">
<button type="submit" class="btn" id="inscription-bouton">Créer mon compte</button>
</form>
<p class="compte-note">Entreprise ? Créez d'abord votre compte, puis passez en compte entreprise dans l'application (numéro de téléphone vérifié, comme dans l'application).</p>
<p class="compte-erreur" id="inscription-erreur" role="alert" hidden></p>
</div>
<p class="compte-note">Vos informations restent les vôtres : un compte connecté ne voit que ses propres informations. <a href="https://fredwalt72.github.io/politiques-confidentialite/incontournable-floride.html">Politique de confidentialité</a></p>
</div>
</div>
<script type="module">
import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import { getAuth, onAuthStateChanged, createUserWithEmailAndPassword,
  signInWithEmailAndPassword, signOut, sendPasswordResetEmail,
  GoogleAuthProvider, signInWithPopup }
  from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";
import { getFirestore, doc, getDoc, setDoc }
  from "https://www.gstatic.com/firebasejs/10.14.1/firebase-firestore.js";

const app = initializeApp(__FIREBASE_CONFIG__);
const auth = getAuth(app);
auth.languageCode = "fr";
const db = getFirestore(app);
const $ = (id) => document.getElementById(id);

// Messages génériques : ne jamais révéler si un courriel a un compte.
function messageErreur(e) {
  const code = (e && e.code) || "";
  if (code === "auth/invalid-email") return "L'adresse courriel n'est pas valide.";
  if (code === "auth/weak-password") return "Mot de passe trop faible : 6 caractères minimum.";
  if (code === "auth/network-request-failed") return "Pas de connexion Internet. Réessaie quand le réseau revient.";
  if (code === "auth/too-many-requests") return "Trop de tentatives. Attends quelques minutes avant de réessayer.";
  if (code === "auth/popup-closed-by-user" || code === "auth/cancelled-popup-request") return "";
  if (code === "auth/unauthorized-domain") return "La connexion Google n'est pas encore activée pour ce site. Utilise ton courriel et ton mot de passe.";
  return "Ça n'a pas fonctionné. Vérifie ton courriel et ton mot de passe, puis réessaie.";
}
function montrer(id, texte) {
  const el = $(id);
  el.textContent = texte || "";
  el.hidden = !texte;
}

// Même naissance de profil que l'application (assurerProfil) : mêmes
// champs, rôle toujours « particulier », marque pionnier dans la
// fenêtre de la première année (limite par défaut 2027-12-01 exclue,
// src/lib/pionnier.js).
async function assurerProfil(user, prenomSuggere) {
  const ref = doc(db, "users", user.uid);
  const snap = await getDoc(ref);
  if (snap.exists()) return snap.data();
  const maintenant = new Date();
  const donnees = {
    prenom: String(prenomSuggere || "").trim().slice(0, 200),
    role: "particulier",
    cree: maintenant.toISOString(),
    pionnier: maintenant.toISOString().slice(0, 10) < "2027-12-01",
  };
  await setDoc(ref, donnees, { merge: true });
  return donnees;
}

let prenomEnAttente = "";
onAuthStateChanged(auth, async (user) => {
  $("compte-chargement").hidden = true;
  if (!user) {
    $("compte-connecte").hidden = true;
    $("compte-deconnecte").hidden = false;
    return;
  }
  $("compte-deconnecte").hidden = true;
  $("compte-connecte").hidden = false;
  $("compte-courriel").textContent = user.email || "";
  let profil = null;
  try {
    const suggere = prenomEnAttente
      || (user.displayName ? user.displayName.split(" ")[0] : "");
    profil = await assurerProfil(user, suggere);
  } catch (e) { /* le profil se recréera à la prochaine connexion */ }
  prenomEnAttente = "";
  const prenom = (profil && profil.prenom)
    || (user.email ? user.email.split("@")[0] : "");
  $("compte-bonjour").textContent = prenom ? "Bonjour, " + prenom : "Bonjour";
  const role = (profil && profil.role) || "particulier";
  $("compte-role").textContent = role === "entreprise" ? "Entreprise" : "Particulier";
  const statut = profil && profil.entrepriseStatut;
  if (role === "entreprise" && statut) {
    $("compte-statut-titre").hidden = false;
    $("compte-statut").hidden = false;
    $("compte-statut").textContent = statut === "validee"
      ? "Validée" : "En attente de validation";
  }
  $("compte-pionnier").textContent = (profil && profil.pionnier)
    ? "Pionnier — avantages à vie" : "Membre FrancoPhare";
});

function occuper(id, oui, texte) {
  const b = $(id);
  b.disabled = oui;
  if (texte) b.textContent = texte;
}

$("form-connexion").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  montrer("connexion-erreur", ""); montrer("connexion-succes", "");
  occuper("connexion-bouton", true, "Un instant…");
  try {
    await signInWithEmailAndPassword(auth,
      $("connexion-courriel").value.trim(), $("connexion-mdp").value);
    $("connexion-mdp").value = "";
  } catch (e) {
    montrer("connexion-erreur", messageErreur(e));
  } finally {
    occuper("connexion-bouton", false, "Se connecter");
  }
});

$("compte-google").addEventListener("click", async () => {
  montrer("connexion-erreur", ""); montrer("connexion-succes", "");
  try {
    await signInWithPopup(auth, new GoogleAuthProvider());
  } catch (e) {
    montrer("connexion-erreur", messageErreur(e));
  }
});

$("compte-oublie").addEventListener("click", async () => {
  montrer("connexion-erreur", ""); montrer("connexion-succes", "");
  const courriel = $("connexion-courriel").value.trim();
  if (!courriel) {
    montrer("connexion-erreur", "Écris ton courriel, puis touche « Mot de passe oublié ».");
    return;
  }
  try { await sendPasswordResetEmail(auth, courriel); } catch (e) { /* réponse identique, compte ou non */ }
  montrer("connexion-succes",
    "Si un compte existe avec ce courriel, un lien pour changer le mot de passe vient d'être envoyé.");
});

$("form-inscription").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  montrer("inscription-erreur", "");
  occuper("inscription-bouton", true, "Un instant…");
  prenomEnAttente = $("inscription-prenom").value.trim();
  try {
    await createUserWithEmailAndPassword(auth,
      $("inscription-courriel").value.trim(), $("inscription-mdp").value);
    $("inscription-mdp").value = "";
  } catch (e) {
    prenomEnAttente = "";
    const code = (e && e.code) || "";
    montrer("inscription-erreur",
      code === "auth/email-already-in-use"
        ? "Impossible de créer le compte avec ce courriel. Si tu as déjà un compte, connecte-toi ou utilise « Mot de passe oublié »."
        : messageErreur(e));
  } finally {
    occuper("inscription-bouton", false, "Créer mon compte");
  }
});

$("compte-deconnexion").addEventListener("click", async () => {
  montrer("compte-erreur-connecte", "");
  try { await signOut(auth); }
  catch (e) { montrer("compte-erreur-connecte", "La déconnexion n'a pas fonctionné. Réessaie."); }
});
</script>""".replace("__FIREBASE_CONFIG__", FIREBASE_CONFIG_JS)


def main():
    _, rep = lire_onglet("REPERTOIRE")
    _, evt = lire_onglet("Evenements")
    _, ven = lire_onglet("Vendre")
    _, lou = lire_onglet("Louer")
    _, grp = lire_onglet("Groupes")
    _, jrn = lire_onglet("Journaux")
    _, cfg = lire_onglet("Config")
    config = {(r.get("Cle") or "").strip(): (r.get("Valeur") or "") for r in cfg}
    global BANDEAU_HTML, ACCUEIL_HTML
    BANDEAU_HTML = construire_bandeau(config)
    accueil_html = construire_accueil(config)
    ACCUEIL_HTML = ""

    slugs = Slugs()
    entreprises = []
    for r in rep:
        nom = (r.get("Name") or "").strip()
        if not nom:
            continue
        entreprises.append({
            "nom": nom,
            "categorie": (r.get("Catégorie") or "Divers").strip() or "Divers",
            "ville": (r.get("Ville") or "").strip(),
            "adresse": (r.get("Adresse") or "").strip(),
            "tel": (r.get("Téléphone") or "").strip(),
            "langue": (r.get("Langue") or "").strip(),
            "note": (r.get("Note") or "").strip(),
            "image": (r.get("Image") or r.get("Lien Image") or "").strip(),
            "courriel": (r.get("Courriel") or "").strip(),
            "site": (r.get("Site Internet") or "").strip(),
            "verifie": (r.get("Vérifié") or "").strip().lower() == "oui",
            "pionnier": (r.get("Pionnier") or "").strip().lower() == "oui",
            "lat": (r.get("Latitude") or "").strip().replace(",", "."),
            "lng": (r.get("Longitude") or "").strip().replace(",", "."),
            "lien_google": (r.get("Lien Google") or "").strip(),
        })
    for e in entreprises:
        e["slug"] = slugs.unique(e["nom"] + "-" + (e["ville"] or e["categorie"]))

    categories = sorted({e["categorie"] for e in entreprises})
    villes = sorted({e["ville"] for e in entreprises if e["ville"]})
    cat_slug = {c: slugifier(c) for c in categories}
    vil_slug = {v: slugifier(v) for v in villes}
    geo = [e for e in entreprises if e["lat"] and e["lng"]]

    # Pages ville x service (phase 3 SEO, 2026-12-17) : seulement les
    # combinaisons avec au moins 3 vraies fiches dans le classeur.
    combos = {}
    for e in entreprises:
        if e["ville"]:
            combos.setdefault((e["categorie"], e["ville"]), []).append(e)
    combos = {k: sorted(v, key=lambda e: (not e["verifie"], e["nom"]))
              for k, v in combos.items() if len(v) >= 3}
    combo_slug = {}
    for (c, v) in combos:
        libelle, _ = cat_ville(c)
        combo_slug[(c, v)] = slugifier(f"{libelle} {v}")
    combos_par_cat = {}
    combos_par_ville = {}
    for (c, v), items in combos.items():
        combos_par_cat.setdefault(c, []).append((v, len(items)))
        combos_par_ville.setdefault(v, []).append((c, len(items)))
    for lst in list(combos_par_cat.values()) + list(combos_par_ville.values()):
        lst.sort(key=lambda x: -x[1])

    # ---------------------------------------------------------- fichiers fixes
    ecrire("styles.css", CSS)
    ecrire("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n")

    # ---------------------------------------------------------- page entreprise
    for e in entreprises:
        lignes = []
        if e["ville"]:
            lignes.append(f"<dt>Ville</dt><dd><a href=\"/villes/{vil_slug[e['ville']]}.html\">{ech(e['ville'])}</a></dd>")
        if e["adresse"]:
            lignes.append(f"<dt>Adresse</dt><dd>{ech(e['adresse'])}</dd>")
        if e["tel"]:
            lignes.append(f'<dt>Téléphone</dt><dd><a href="#" class="tel-masque" data-t="{tel_masque(e["tel"])}">Afficher le numéro</a></dd>')
        if e["courriel"]:
            lignes.append(f'<dt>Courriel</dt><dd><a href="#" class="courriel-masque" data-c="{courriel_masque(e["courriel"])}">Afficher le courriel</a></dd>')
        if e["site"]:
            lignes.append(f"<dt>Site web</dt><dd><a href=\"{ech(site_href(e['site']))}\" rel=\"noopener\" target=\"_blank\">{ech(e['site'])}</a></dd>")
        if e["langue"]:
            lignes.append(f"<dt>Langue</dt><dd>{ech(e['langue'])}</dd>")
        verifie = ' <span class="badge verifie">✓ Vérifié</span>' if e["verifie"] else ""
        pionnier = ' <span class="badge pionnier"><img src="/badge-pionnier.png" alt="">Pionnier</span>' if e.get("pionnier") else ""
        img = f'<img class="hero" src="{ech(e["image"])}" alt="{ech(e["nom"])}" loading="lazy">' if e["image"] else ""
        desc = f'<p class="desc">{ech(e["note"])}</p>' if e["note"] else ""
        _, libelle = cat_client(e["categorie"])
        fr = est_francophone(e["langue"])
        titre = f"{e['nom']} — {libelle}"
        if e["ville"]:
            titre += f" à {e['ville']}"
        if fr:
            titre += ", francophone en Floride"
        titre += " | FrancoPhare"
        meta = f"{e['nom']} : {libelle}"
        if e["ville"]:
            meta += f" à {e['ville']}"
        if fr:
            meta += ", accueil en français en Floride"
        meta += "."
        if e["adresse"]:
            meta += f" Adresse : {e['adresse']}."
        meta += " Fiche du répertoire FrancoPhare."
        # JSON-LD LocalBusiness : champs réels seulement. Téléphone et
        # courriel volontairement absents : la page les masque derrière
        # « Afficher », on ne les expose pas en clair aux robots.
        ld_fiche = {
            "@context": "https://schema.org",
            "@type": "LocalBusiness",
            "name": e["nom"],
            "url": f"{BASE_URL}/entreprises/{e['slug']}.html",
        }
        if e["note"]:
            ld_fiche["description"] = e["note"]
        if e["image"]:
            ld_fiche["image"] = e["image"]
        if e["adresse"] or e["ville"]:
            adresse_ld = {"@type": "PostalAddress"}
            if e["adresse"]:
                adresse_ld["streetAddress"] = e["adresse"]
            if e["ville"]:
                adresse_ld["addressLocality"] = e["ville"]
            ld_fiche["address"] = adresse_ld
        try:
            if e["lat"] and e["lng"]:
                ld_fiche["geo"] = {"@type": "GeoCoordinates",
                                   "latitude": float(e["lat"]),
                                   "longitude": float(e["lng"])}
        except ValueError:
            pass
        if e["site"]:
            ld_fiche["sameAs"] = [site_href(e["site"])]
        contenu = f"""<p><a href="/repertoire.html">← Répertoire</a> · <a href="/categories/{cat_slug[e['categorie']]}.html">{ech(e['categorie'])}</a></p>
<div class="fiche">
<span class="cat">{ech(e['categorie'])}</span>
<h1>{ech(e['nom'])}{verifie}{pionnier}</h1>
{img}{desc}
<dl>{''.join(lignes)}</dl>
<div class="actions">{liens_entreprise(e)}</div>
</div>"""
        ecrire(f"entreprises/{e['slug']}.html",
              page(titre, meta, contenu, og_image=e["image"], json_ld=ld_fiche))

    # ---------------------------------------------------------- pages catégorie
    for c in categories:
        items = [e for e in entreprises if e["categorie"] == c]
        items.sort(key=lambda e: (not e["verifie"], e["ville"], e["nom"]))
        cartes = "".join(carte_entreprise(e) for e in items)
        titre_cat, _ = cat_client(c)
        par_ville = ""
        if combos_par_cat.get(c):
            liens = "".join(
                f'<a href="/services/{combo_slug[(c, v)]}.html">{ech(v)} ({n})</a>'
                for v, n in combos_par_cat[c])
            par_ville = f'<h2>Par ville</h2><div class="pilules">{liens}</div>'
        contenu = f"""<h1>{ech(titre_cat)}</h1>
<p class="sous-titre">{len(items)} entreprise(s) en Floride où l'on vous accueille en français.</p>
<div class="grille">{cartes}</div>{par_ville}"""
        ld_cat = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": titre_cat,
            "numberOfItems": len(items),
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": e["nom"],
                 "url": f"{BASE_URL}/entreprises/{e['slug']}.html"}
                for i, e in enumerate(items)],
        }
        ecrire(f"categories/{cat_slug[c]}.html",
              page(f"{titre_cat} | FrancoPhare",
                   f"{titre_cat} : {len(items)} adresses où l'on vous accueille en français, dans le répertoire FrancoPhare.",
                   contenu, json_ld=ld_cat))

    # ---------------------------------------------------------- pages ville
    for v in villes:
        items = [e for e in entreprises if e["ville"] == v]
        items.sort(key=lambda e: (not e["verifie"], e["categorie"], e["nom"]))
        cartes = "".join(carte_entreprise(e) for e in items)
        par_service = ""
        if combos_par_ville.get(v):
            liens = "".join(
                f'<a href="/services/{combo_slug[(c, v)]}.html">{ech(cat_ville(c)[0])} ({n})</a>'
                for c, n in combos_par_ville[v])
            par_service = f'<h2>Par service à {ech(v)}</h2><div class="pilules">{liens}</div>'
        contenu = f"""<h1>Commerces francophones à {ech(v)}</h1>
<p class="sous-titre">{len(items)} entreprise(s) à {ech(v)}, où l'on vous accueille en français.</p>
<div class="grille">{cartes}</div>{par_service}"""
        ld_ville = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": f"Commerces francophones à {v}",
            "numberOfItems": len(items),
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": e["nom"],
                 "url": f"{BASE_URL}/entreprises/{e['slug']}.html"}
                for i, e in enumerate(items)],
        }
        ecrire(f"villes/{vil_slug[v]}.html",
              page(f"Commerces francophones à {v} | FrancoPhare",
                   f"Commerces et services francophones à {v} : {len(items)} adresses du répertoire FrancoPhare.",
                   contenu, json_ld=ld_ville))

    # ---------------------------------------------------------- pages ville x service
    # « francophone » dans le titre seulement si au moins une fiche de la
    # combinaison confirme l'accueil en français ; le texte précise
    # toujours combien de fiches le confirment. Aucun contact en clair :
    # les cartes lient vers les fiches, où téléphone et courriel sont masqués.
    for (c, v), items in sorted(combos.items()):
        libelle, accord = cat_ville(c)
        nb_fr = sum(1 for e in items if est_francophone(e["langue"]))
        if nb_fr:
            titre_combo = f"{libelle} {accord} à {v}"
            intro = (f"{len(items)} adresses du répertoire FrancoPhare à {v}, "
                     f"dont {nb_fr} où l'accueil en français est confirmé dans nos données.")
        else:
            titre_combo = f"{libelle} à {v}"
            intro = (f"{len(items)} adresses du répertoire FrancoPhare à {v}. "
                     "L'accueil en français n'y est pas encore confirmé dans nos données : "
                     "appelez avant de vous déplacer.")
        cartes = "".join(carte_entreprise(e) for e in items)
        contenu = f"""<p><a href="/categories/{cat_slug[c]}.html">← {ech(cat_client(c)[0])}</a> · <a href="/villes/{vil_slug[v]}.html">Commerces francophones à {ech(v)}</a></p>
<h1>{ech(titre_combo)}</h1>
<p class="sous-titre">{ech(intro)} Les fiches vérifiées par notre équipe portent le badge « Vérifié ».</p>
<div class="grille">{cartes}</div>
<p>Voir aussi : <a href="/categories/{cat_slug[c]}.html">{ech(cat_client(c)[0])}</a> · <a href="/villes/{vil_slug[v]}.html">tous les commerces francophones à {ech(v)}</a> · <a href="/carte.html">la carte des commerces</a></p>"""
        ld_combo = {
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": titre_combo,
            "numberOfItems": len(items),
            "itemListElement": [
                {"@type": "ListItem", "position": i + 1, "name": e["nom"],
                 "url": f"{BASE_URL}/entreprises/{e['slug']}.html"}
                for i, e in enumerate(items)],
        }
        ecrire(f"services/{combo_slug[(c, v)]}.html",
              page(f"{titre_combo} | FrancoPhare",
                   f"{titre_combo} : {intro} Fiches et adresses dans le répertoire FrancoPhare.",
                   contenu, json_ld=ld_combo))

    # ---------------------------------------------------------- transport
    contenu = """<h1>Transport de véhicules</h1>
<p class="sous-titre">Un véhicule à faire transporter sur une remorque, ou une place libre sur la tienne ? Le babillard Transport de FrancoPhare jumelle les deux, entre francophones.</p>
<div class="grille">
<article class="carte"><img src="/transport-offre.png" alt="" style="width:110px;height:110px;object-fit:contain;display:block;margin:0 auto 8px"><h3>J'ai de la place pour transporter un véhicule</h3><p class="note">Ta remorque a de la place libre sur un trajet ? Crée ton annonce dans l'espace des offres de l'application.</p></article>
<article class="carte"><img src="/transport-demande.png" alt="" style="width:110px;height:110px;object-fit:contain;display:block;margin:0 auto 8px"><h3>Je veux faire transporter mon véhicule</h3><p class="note">Tu cherches quelqu'un pour transporter ton véhicule ? Crée ton annonce dans l'espace des demandes de l'application.</p></article>
</div>
<p>Les annonces sont anonymes : seul le trajet, la date et le rayon s'affichent — jamais un nom ni un téléphone. Aucun prix n'est affiché : il se discute en privé, après le contact. Les coordonnées ne sont montrées qu'aux comptes entreprise validés par notre équipe.</p>
<p>Les annonces se créent et se consultent dans l'application FrancoPhare, disponible sur l'App Store et Google Play.</p>"""
    ecrire("transport.html", page(
        "Transport de véhicules | FrancoPhare",
        "Le babillard Transport de FrancoPhare : faire transporter un véhicule sur une remorque, ou offrir une place libre sur la sienne. Annonces anonymes entre francophones.",
        contenu, actif=""))

    # ---------------------------------------------------------- accueil (répertoire)
    nb_cat = {c: sum(1 for e in entreprises if e["categorie"] == c) for c in categories}
    boutons_cat = ('<button type="button" data-cat="" class="actif">Toutes</button>' + "".join(
        f'<button type="button" data-cat="{ech(c)}">{ech(c)} <span class="n">{nb_cat[c]}</span></button>'
        for c in categories))
    opts_vil = "".join(f'<option value="{ech(v)}">{ech(v)}</option>' for v in villes)
    donnees = [{
        "n": e["nom"], "c": e["categorie"], "v": e["ville"], "s": e["slug"],
        "note": e["note"], "img": e["image"], "vf": e["verifie"], "pn": e["pionnier"],
    } for e in entreprises]
    donnees_json = json.dumps(donnees, ensure_ascii=False)
    contenu = f"""<h1>Répertoire des francophones</h1>
<p class="sous-titre">{len(entreprises)} entreprises et services où l'on vous accueille en français.</p>
<div class="filtres">
<input type="search" id="q" placeholder="Rechercher un commerce, un service…" aria-label="Rechercher">
<select id="vil" aria-label="Ville"><option value="">Toutes les villes</option>{opts_vil}</select>
</div>
<div class="cats-boutons" id="cats">{boutons_cat}</div>
<p class="compteur" id="compteur"></p>
<div class="grille" id="resultats"></div>
<h2>Parcourir par catégorie</h2>
<div class="pilules">{''.join(f'<a href="/categories/{cat_slug[c]}.html">{ech(c)}</a>' for c in categories)}</div>
<h2>Parcourir par ville</h2>
<div class="pilules">{''.join(f'<a href="/villes/{vil_slug[v]}.html">{ech(v)}</a>' for v in villes)}</div>
<script>
var DONNEES = {donnees_json};
var q=document.getElementById('q'), catSel='',
    vil=document.getElementById('vil'), res=document.getElementById('resultats'),
    cpt=document.getElementById('compteur');
function esc(s){{return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
function ini(n){{var m=String(n||'').split(/\s+/).filter(function(w){{return /^[A-Za-zÀ-ÿ]/.test(w);}});return ((m[0]?m[0][0]:'F')+(m[1]?m[1][0]:'')).toUpperCase();}}
function filtrer(){{
  var t=q.value.trim().toLowerCase();
  var liste=DONNEES.filter(function(e){{
    if(catSel && e.c!==catSel) return false;
    if(vil.value && e.v!==vil.value) return false;
    if(t && (e.n+' '+e.c+' '+e.v+' '+(e.note||'')).toLowerCase().indexOf(t)<0) return false;
    return true;
  }});
  liste.sort(function(a,b){{return (b.vf?1:0)-(a.vf?1:0);}});
  cpt.textContent=liste.length+' résultat(s)';
  res.innerHTML=liste.map(function(e){{
    return '<a class="carte" href="/entreprises/'+e.s+'.html">'
      +(e.img?'<img src="'+esc(e.img)+'" alt="" loading="lazy">':'<span class="sans-photo">'+ini(e.n)+'</span>')
      +'<span class="cat">'+esc(e.c)+'</span>'
      +'<h3>'+esc(e.n)+(e.vf?' <span class="badge verifie">✓ Vérifié</span>':'')+(e.pn?' <span class="badge pionnier"><img src="/badge-pionnier.png" alt="">Pionnier</span>':'')+'</h3>'
      +'<p class="ville">'+esc(e.v)+'</p>'
      +(e.note?'<p class="note">'+esc(e.note)+'</p>':'')+'</a>';
  }}).join('');
}}
[q,vil].forEach(function(el){{el.addEventListener('input',filtrer);}});
document.querySelectorAll('#cats button').forEach(function(b){{b.addEventListener('click',function(){{
  document.querySelectorAll('#cats button').forEach(function(x){{x.classList.remove('actif');}});
  b.classList.add('actif'); catSel=b.getAttribute('data-cat'); filtrer();
}});}});
var params=new URLSearchParams(location.search);
var q0=params.get('q'); if(q0) q.value=q0;
var v0=params.get('v'); if(v0) vil.value=v0;
var c0=params.get('cat');
if(c0){{ catSel=c0; document.querySelectorAll('#cats button').forEach(function(x){{ x.classList.toggle('actif', x.getAttribute('data-cat')===c0); }}); }}
filtrer();
</script>"""
    ecrire("repertoire.html", page(
        "Répertoire des francophones | FrancoPhare",
        f"Répertoire de {len(entreprises)} commerces et services francophones : restauration, santé, immobilier, construction et plus. FrancoPhare, le guide des francophones.",
        contenu, actif="repertoire"))

    # ---------------------------------------------------------- carte
    points = [{"n": e["nom"], "c": e["categorie"], "v": e["ville"],
               "s": e["slug"], "lat": float(e["lat"]), "lng": float(e["lng"])}
              for e in geo]
    centres_villes = {}
    for e in geo:
        if e["ville"] and e["ville"] not in centres_villes:
            centres_villes[e["ville"]] = [float(e["lat"]), float(e["lng"])]
    opts_vil_carte = "".join(
        f'<option value="{ech(v)}">{ech(v)}</option>' for v in sorted(centres_villes))
    contenu = f"""<h1>Carte des commerces francophones</h1>
<p class="sous-titre">{len(points)} entreprises géolocalisées. Touchez une épingle pour voir la fiche.</p>
<div class="filtres">
<select id="ville-centre" aria-label="Ville de départ"><option value="">Partout</option>{opts_vil_carte}</select>
<select id="rayon" aria-label="Rayon"><option value="0">Sans limite de rayon</option><option value="10">10 km</option><option value="25">25 km</option><option value="50">50 km</option><option value="100">100 km</option></select>
<button class="btn" id="geo" type="button">Autour de moi</button>
</div>
<p class="compteur" id="compteur-carte"></p>
<div id="carte"></div>
<link rel="stylesheet" href="vendor/leaflet/leaflet.css">
<script src="vendor/leaflet/leaflet.js"></script>
<script>
var POINTS = {json.dumps(points, ensure_ascii=False)};
var VILLES = {json.dumps(centres_villes, ensure_ascii=False)};
var carte = L.map('carte').setView([26.1, -80.15], 9);
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}}).addTo(carte);
var groupe = L.layerGroup().addTo(carte);
var centre = null;
function km(a, b, c, d){{var R=6371, p=Math.PI/180;
  var x=(c-a)*p, y=(d-b)*p;
  var h=Math.sin(x/2)*Math.sin(x/2)+Math.cos(a*p)*Math.cos(c*p)*Math.sin(y/2)*Math.sin(y/2);
  return 2*R*Math.asin(Math.sqrt(h));}}
function afficher(){{
  groupe.clearLayers();
  var rayon=parseFloat(document.getElementById('rayon').value);
  var n=0;
  POINTS.forEach(function(p){{
    if(centre && rayon>0 && km(centre[0], centre[1], p.lat, p.lng)>rayon) return;
    n++;
    L.marker([p.lat, p.lng]).addTo(groupe).bindPopup(
      '<strong>'+p.n+'</strong><br>'+p.c+' · '+p.v
      +'<br><a href="/entreprises/'+p.s+'.html">Voir la fiche</a>');
  }});
  document.getElementById('compteur-carte').textContent=n+' entreprise(s) affichée(s)';
  if(n>0) carte.fitBounds(groupe.getBounds().pad(0.1));
}}
document.getElementById('ville-centre').addEventListener('change', function(ev){{
  var v=ev.target.value;
  if(v && VILLES[v]){{centre=VILLES[v]; carte.setView(centre, 11);}}
  else centre=null;
  afficher();
}});
document.getElementById('rayon').addEventListener('change', afficher);
document.getElementById('geo').addEventListener('click', function(){{
  if(!navigator.geolocation){{alert('Géolocalisation non disponible sur ce navigateur.'); return;}}
  navigator.geolocation.getCurrentPosition(function(pos){{
    centre=[pos.coords.latitude, pos.coords.longitude];
    carte.setView(centre, 11);
    if(document.getElementById('rayon').value==='0') document.getElementById('rayon').value='25';
    afficher();
  }}, function(){{alert('Impossible de vous localiser.');}});
}});
afficher();
</script>"""
    ecrire("carte.html", page(
        "Carte des commerces francophones | FrancoPhare",
        f"Carte interactive de {len(points)} commerces et services francophones, avec filtre par rayon. FrancoPhare.",
        contenu, actif="carte"))

    # ---------------------------------------------------------- événements
    evenements = []
    for r in evt:
        nom = (r.get("Nom de l'événement") or "").strip()
        debut = parse_date(r.get("Date de début") or "")
        fin = parse_date(r.get("Date de fin") or "") or debut
        if not nom or not debut or not fin:
            continue
        if fin < TODAY:
            continue
        evenements.append({
            "nom": nom, "lieu": (r.get("Lieu") or "").strip(),
            "heure": (r.get("Heure") or "").strip(),
            "billets": (r.get("Billetterie") or "").strip(),
            "lien": (r.get("LIen") or "").strip(),
            "image": (r.get("Image") or "").strip(),
            "debut": debut, "fin": fin,
            "lat": (r.get("Lat") or "").strip(),
            "lng": (r.get("Lng") or "").strip(),
        })
    evenements.sort(key=lambda e: (e["debut"], e["nom"]))
    blocs = []
    for e in evenements:
        d = date_fr(e["debut"].strftime("%d/%m/%Y"))
        if e["fin"] != e["debut"]:
            d += " au " + date_fr(e["fin"].strftime("%d/%m/%Y"))
        img = visuel(e["image"], e["nom"])
        lien = ""
        if e["lien"]:
            lien = f'<p><a href="{ech(e["lien"])}" rel="noopener" target="_blank">Site de l\'événement</a></p>'
        itin = ""
        if e["lat"] and e["lng"]:
            itin = f' · <a href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(e["lat"])},{ech(e["lng"])}" rel="noopener" target="_blank">Itinéraire</a>'
        elif e["lieu"]:
            itin = f' · <a href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(e["lieu"])}" rel="noopener" target="_blank">Itinéraire</a>'
        blocs.append(f"""<article class="carte">
{img}<p class="evt-date">{ech(d)}{(' · ' + ech(e['heure'])) if e['heure'] else ''}</p>
<h3>{ech(e['nom'])}</h3>
<p class="ville">{ech(e['lieu'])}{itin}</p>
{('<p class="note">' + ech(e['billets']) + '</p>') if e['billets'] else ''}
{lien}</article>""")
    contenu = f"""<h1>Événements à venir</h1>
<p class="sous-titre">{len(evenements)} événement(s) francophones et à ne pas manquer.</p>
<div class="grille">{''.join(blocs)}</div>"""
    ecrire("evenements.html", page(
        "Événements francophones | FrancoPhare",
        f"Événements à venir pour les francophones : {len(evenements)} sorties, spectacles et festivals. FrancoPhare.",
        contenu, actif="evenements"))

    # ---------------------------------------------------------- immobilier
    annonces = []
    sl_imm = Slugs()
    for r, kind in [(r, "vendre") for r in ven] + [(r, "louer") for r in lou]:
        nom = (r.get("Nom de la propriété") or "").strip()
        if not nom:
            continue
        if kind == "vendre" and (r.get("Statut") or "").strip().lower() == "vendu":
            continue
        photos = [p.strip() for p in (r.get("Photos") or "").split("|") if p.strip()]
        if not photos and (r.get("Image") or "").strip():
            photos = [(r.get("Image") or "").strip()]
        annonces.append({
            "nom": nom, "kind": kind,
            "desc": (r.get("Description") or "").strip(),
            "adresse": (r.get("Adresse") or "").strip(),
            "ville": (r.get("ville") or "").strip(),
            "chambres": (r.get("Nombre de chambres") or "").strip(),
            "tel": (r.get("Téléphone Proprio") or "").strip(),
            "courriel": (r.get("Email du propriétaire") or "").strip(),
            "prix": (r.get("Prix") or "").strip(),
            "unite": (r.get("Unité de temps") or "").strip(),
            "plus55": (r.get("55 Ans et +") or "").strip().upper() == "TRUE",
            "agent": (r.get("Agent") or "").strip(),
            "lien_fb": (r.get("Lien Facebook") or "").strip(),
            "photos": photos,
        })
    for a in annonces:
        a["slug"] = sl_imm.unique(a["nom"])
    vendre = [a for a in annonces if a["kind"] == "vendre"]
    louer = [a for a in annonces if a["kind"] == "louer"]

    def carte_annonce(a):
        img = visuel(a["photos"][0], a["nom"]) if a["photos"] else visuel("", a["nom"])
        p = prix_fmt(a["prix"], a["unite"])
        meta = " · ".join(x for x in [
            a["ville"], f"{a['chambres']} ch." if a["chambres"] else "",
            "55 ans et +" if a["plus55"] else ""] if x)
        return (f'<a class="carte" href="/immobilier/{a["slug"]}.html">{img}'
                f'<span class="cat">{ech(p) if p else "Prix sur demande"}</span>'
                f'<h3>{ech(a["nom"])}</h3><p class="ville">{ech(meta)}</p></a>')

    contenu = f"""<h1>Immobilier</h1>
<p class="sous-titre">Annonces de la communauté francophone : à vendre et à louer.</p>
<h2>À vendre ({len(vendre)})</h2>
<div class="grille">{''.join(carte_annonce(a) for a in vendre)}</div>
<h2>À louer ({len(louer)})</h2>
<div class="grille">{''.join(carte_annonce(a) for a in louer)}</div>"""
    ecrire("immobilier.html", page(
        "Immobilier francophone — à vendre et à louer | FrancoPhare",
        f"Immobilier pour les francophones : {len(vendre)} propriété(s) à vendre et {len(louer)} à louer. FrancoPhare.",
        contenu, actif="immobilier"))

    for a in annonces:
        p = prix_fmt(a["prix"], a["unite"])
        lignes = []
        if a["ville"]:
            lignes.append(f"<dt>Ville</dt><dd>{ech(a['ville'])}</dd>")
        if a["adresse"]:
            lignes.append(f"<dt>Adresse</dt><dd>{ech(a['adresse'])}</dd>")
        if a["chambres"]:
            lignes.append(f"<dt>Chambres</dt><dd>{ech(a['chambres'])}</dd>")
        if a["plus55"]:
            lignes.append(f"<dt>Communauté</dt><dd>55 ans et +</dd>")
        if a["agent"]:
            lignes.append(f"<dt>Agent</dt><dd>{ech(a['agent'])}</dd>")
        if a["tel"]:
            lignes.append(f'<dt>Téléphone</dt><dd><a href="#" class="tel-masque" data-t="{tel_masque(a["tel"])}">Afficher le numéro</a></dd>')
        if a["courriel"]:
            lignes.append(f'<dt>Courriel</dt><dd><a href="#" class="courriel-masque" data-c="{courriel_masque(a["courriel"])}">Afficher le courriel</a></dd>')
        galerie = ""
        if len(a["photos"]) > 1:
            galerie = '<div class="galerie">' + "".join(
                f'<img src="{ech(u)}" alt="" loading="lazy">' for u in a["photos"][1:]) + "</div>"
        hero = f'<img class="hero" src="{ech(a["photos"][0])}" alt="{ech(a["nom"])}" loading="lazy">' if a["photos"] else ""
        actions = []
        if a["tel"]:
            actions.append(f'<a class="btn tel-masque" href="#" data-t="{tel_masque(a["tel"])}">Appeler</a>')
        if a["courriel"]:
            actions.append(f'<a class="btn secondaire courriel-masque" href="#" data-c="{courriel_masque(a["courriel"])}">Afficher le courriel</a>')
        if a["lien_fb"]:
            actions.append(f'<a class="btn secondaire" href="{ech(a["lien_fb"])}" rel="noopener" target="_blank">Voir l\'annonce Facebook</a>')
        if a["adresse"]:
            actions.append(f'<a class="btn secondaire" href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(a["adresse"])}" rel="noopener" target="_blank">Itinéraire</a>')
        kind_lib = "À vendre" if a["kind"] == "vendre" else "À louer"
        contenu = f"""<p><a href="/immobilier.html">← Immobilier</a></p>
<div class="fiche">
<span class="cat">{kind_lib}{(' · ' + ech(p)) if p else ''}</span>
<h1>{ech(a['nom'])}</h1>
{hero}{galerie}
<p class="desc">{ech(a['desc'])}</p>
<dl>{''.join(lignes)}</dl>
<div class="actions">{''.join(actions)}</div>
</div>"""
        ecrire(f"immobilier/{a['slug']}.html", page(
            f"{a['nom']} — {kind_lib} | FrancoPhare",
            f"{a['nom']} ({kind_lib.lower()}) : {a['desc'][:140]}" if a["desc"] else f"{a['nom']} ({kind_lib.lower()}). FrancoPhare.",
            contenu, og_image=a["photos"][0] if a["photos"] else ""))

    # ---------------------------------------------------------- groupes
    groupes = []
    for r in grp:
        nom = (r.get("Nom") or "").strip()
        if not nom:
            continue
        groupes.append({
            "nom": nom, "lien": (r.get("Lien") or "").strip(),
            "desc": (r.get("Description") or "").strip(),
            "photo": (r.get("Photo") or "").strip(),
            "vedette": (r.get("Vedette") or "").strip() not in ("", "0"),
        })
    blocs_g = []
    for g in groupes:
        img = visuel(g["photo"], g["nom"])
        badge = ' <span class="badge verifie">★ En vedette</span>' if g["vedette"] else ""
        desc = f'<p class="note">{ech(g["desc"])}</p>' if g["desc"] else ""
        lien = f'<p><a href="{ech(g["lien"])}" rel="noopener" target="_blank">Voir le groupe</a></p>' if g["lien"] else ""
        blocs_g.append(f'<article class="carte">{img}<h3>{ech(g["nom"])}{badge}</h3>{desc}{lien}</article>')
    contenu = f"""<h1>Groupes Facebook francophones</h1>
<p class="sous-titre">{len(groupes)} groupe(s) où les francophones échangent, s'entraident et partagent leurs bons plans.</p>
<div class="grille">{''.join(blocs_g)}</div>"""
    ecrire("groupes.html", page(
        "Groupes Facebook francophones | FrancoPhare",
        f"Les groupes Facebook des francophones : {len(groupes)} communautés de snowbirds et d'expatriés. FrancoPhare.",
        contenu, actif="groupes"))

    # ---------------------------------------------------------- journaux
    journaux = []
    for r in jrn:
        nom = (r.get("Name") or "").strip()
        if not nom:
            continue
        journaux.append({
            "nom": nom, "image": (r.get("image") or "").strip(),
            "desc": (r.get("Description") or "").strip(),
            "lien": (r.get("Lien") or "").strip(),
        })
    blocs_j = []
    for j in journaux:
        img = visuel(j["image"], j["nom"])
        desc = f'<p class="note">{ech(j["desc"])}</p>' if j["desc"] else ""
        lien = f'<p><a href="{ech(j["lien"])}" rel="noopener" target="_blank">Lire le journal</a></p>' if j["lien"] else ""
        blocs_j.append(f'<article class="carte">{img}<h3>{ech(j["nom"])}</h3>{desc}{lien}</article>')
    contenu = f"""<h1>Journaux francophones</h1>
<p class="sous-titre">{len(journaux)} média(s) en français pour la communauté francophone.</p>
<div class="grille">{''.join(blocs_j)}</div>"""
    ecrire("journaux.html", page(
        "Journaux francophones | FrancoPhare",
        f"Les journaux et médias francophones : {len(journaux)} publications en français. FrancoPhare.",
        contenu, actif="journaux"))

    # ---------------------------------------------------------- météo
    villes_meteo = [("Fort Lauderdale", 26.1224, -80.1373), ("Miami", 25.7617, -80.1918),
                    ("West Palm Beach", 26.7056, -80.0364), ("Orlando", 28.5383, -81.3792),
                    ("Tampa", 27.9506, -82.4572), ("Naples", 26.1420, -81.7948)]
    lats = ",".join(str(v[1]) for v in villes_meteo)
    lons = ",".join(str(v[2]) for v in villes_meteo)
    url_meteo = ("https://api.open-meteo.com/v1/forecast?latitude=" + lats + "&longitude=" + lons
                 + "&current=temperature_2m,weather_code"
                 + "&daily=temperature_2m_max,temperature_2m_min,weather_code"
                 + "&timezone=America%2FNew_York&forecast_days=4")
    noms_meteo = json.dumps([v[0] for v in villes_meteo], ensure_ascii=False)
    cartes_meteo = "".join(
        f'<article class="carte" id="meteo-{i}"><h3>{ech(v[0])}</h3><p class="note">Chargement de la météo…</p></article>'
        for i, v in enumerate(villes_meteo))
    contenu = f"""<h1>Météo</h1>
<p class="sous-titre">Le temps qu'il fait, en direct, dans les villes où vivent les francophones. Source : Open-Meteo.</p>
<div class="grille">{cartes_meteo}</div>
<script>
var LIBM={{0:"Ensoleillé",1:"Plutôt ensoleillé",2:"Partiellement nuageux",3:"Couvert",45:"Brouillard",48:"Brouillard givrant",51:"Bruine légère",53:"Bruine",55:"Bruine forte",61:"Pluie légère",63:"Pluie",65:"Pluie forte",71:"Neige légère",73:"Neige",75:"Neige forte",80:"Averses légères",81:"Averses",82:"Averses violentes",95:"Orage",96:"Orage et grêle",99:"Orage et grêle"}};
var NOMS={noms_meteo};
fetch("{url_meteo}").then(function(r){{return r.json();}}).then(function(d){{
  if(!Array.isArray(d)) d=[d];
  d.forEach(function(v,i){{
    var el=document.getElementById('meteo-'+i); if(!el) return;
    var jours=v.daily.time.map(function(t,j){{
      var jr=new Date(t+'T12:00:00').toLocaleDateString('fr-CA',{{weekday:'short'}});
      return '<div><div class="j">'+jr+'</div><strong>'+Math.round(v.daily.temperature_2m_max[j])+'°</strong> / '+Math.round(v.daily.temperature_2m_min[j])+'°<div class="j">'+(LIBM[v.daily.weather_code[j]]||'')+'</div></div>';
    }}).join('');
    el.innerHTML='<h3>'+NOMS[i]+'</h3><p><span style="font-size:1.7rem;font-weight:800;color:var(--petrole-fonce)">'+Math.round(v.current.temperature_2m)+' °C</span> — '+(LIBM[v.current.weather_code]||'')+'</p><div class="meteo-jours">'+jours+'</div>';
  }});
}}).catch(function(){{
  document.querySelectorAll('[id^="meteo-"]').forEach(function(el){{var n=el.querySelector('.note'); if(n) n.textContent='Météo momentanément indisponible.';}});
}});
</script>"""
    ecrire("meteo.html", page(
        "Météo | FrancoPhare",
        "La météo en direct : Fort Lauderdale, Miami, West Palm Beach, Orlando, Tampa, Naples. FrancoPhare.",
        contenu, actif="meteo"))

    # ---------------------------------------------------------- accueil
    evt_json = json.dumps([{
        "nom": e["nom"], "lieu": e["lieu"], "heure": e["heure"],
        "img": e["image"], "ini": initiales(e["nom"]),
        "debut": e["debut"].isoformat(), "fin": e["fin"].isoformat(),
        "label": date_fr(e["debut"].strftime("%d/%m/%Y")) + (
            " au " + date_fr(e["fin"].strftime("%d/%m/%Y")) if e["fin"] != e["debut"] else ""),
    } for e in evenements], ensure_ascii=False)
    url_meteo_fll = ("https://api.open-meteo.com/v1/forecast?latitude=26.1224&longitude=-80.1373"
                     "&current=temperature_2m,weather_code"
                     "&daily=temperature_2m_max,temperature_2m_min"
                     "&timezone=America%2FNew_York&forecast_days=1")
    opts_vil_hero = "".join(f'<option value="{ech(v)}">{ech(v)}</option>' for v in villes)
    nb_epingles = len(points)
    contenu = f"""<div class="hero-photo">
<img src="/photo-plage.jpg" alt="La plage vue du ciel : le sable blanc et l'océan turquoise">
<div class="hero-texte">
<h1>Commerces et services francophones en Floride</h1>
<p class="sous">{len(entreprises)} commerces et services où l'on vous accueille en français, autour de vous.</p>
<form class="hero-recherche" action="/repertoire.html" method="get">
<input type="search" name="q" placeholder="Quoi ? Restaurant, avocat, garage…" aria-label="Quoi">
<select name="v" aria-label="Où"><option value="">Partout</option>{opts_vil_hero}</select>
<button class="btn" type="submit">Rechercher</button>
</form>
<a class="carte-banniere" href="/carte.html">
<span class="cb-titre">🗺️ La carte des francophones</span>
<span class="cb-texte">{nb_epingles} entreprises épinglées sur la carte — touchez pour l'ouvrir, avec le filtre par rayon autour de vous.</span>
<span class="cb-cta">Ouvrir la carte →</span>
</a>
<p class="meteo-ligne" id="meteo-accueil"></p>
</div>
</div>
<h2>Prochains événements</h2>
<div class="defile" id="prochains"></div>
<p><a href="/evenements.html">Tous les événements →</a></p>
<h2>Parcourir</h2>
<div class="grille-app">
<a class="tuile-app" href="/repertoire.html"><span class="ic">💼</span><span class="lb">Répertoire</span></a>
<a class="tuile-app" href="/carte.html"><span class="ic">🗺️</span><span class="lb">Carte</span></a>
<a class="tuile-app" href="/evenements.html"><span class="ic">🎟️</span><span class="lb">Événements</span></a>
<a class="tuile-app" href="/immobilier.html"><span class="ic">🏠</span><span class="lb">Immobilier</span></a>
<a class="tuile-app" href="/groupes.html"><span class="ic">👥</span><span class="lb">Groupes</span></a>
<a class="tuile-app" href="/journaux.html"><span class="ic">📰</span><span class="lb">Journaux</span></a>
<a class="tuile-app" href="/meteo.html"><span class="ic">🌤️</span><span class="lb">Météo</span></a>
<a class="tuile-app" href="/transport.html"><span class="ic">🚗</span><span class="lb">Transport</span></a>
</div>
<h2>FrancoPhare, c'est quoi?</h2>
<div class="grille">
<article class="carte"><h3>On vous accueille en français</h3><p class="note">Des commerces et des services où l'on parle votre langue, près de vous.</p></article>
<article class="carte"><h3>Près de vous</h3><p class="note">Une carte des environs et, dans l'application, le tri par distance pour trouver ce qu'il vous faut autour de vous.</p></article>
<article class="carte"><h3>La communauté</h3><p class="note">Événements, groupes d'échange, journaux francophones et petites annonces immobilières entre particuliers.</p></article>
</div>
<script>
function esc(s){{return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
var LIBM={{0:"Ensoleillé",1:"Plutôt ensoleillé",2:"Partiellement nuageux",3:"Couvert",45:"Brouillard",48:"Brouillard givrant",51:"Bruine légère",53:"Bruine",55:"Bruine forte",61:"Pluie légère",63:"Pluie",65:"Pluie forte",71:"Neige légère",73:"Neige",75:"Neige forte",80:"Averses légères",81:"Averses",82:"Averses violentes",95:"Orage",96:"Orage et grêle",99:"Orage et grêle"}};
fetch("{url_meteo_fll}").then(function(r){{return r.json();}}).then(function(v){{
  var el=document.getElementById('meteo-accueil');
  el.innerHTML='<a href="/meteo.html">🌤️ Fort Lauderdale · '+Math.round(v.current.temperature_2m)+' °C — '+(LIBM[v.current.weather_code]||'')+' · max '+Math.round(v.daily.temperature_2m_max[0])+'°, min '+Math.round(v.daily.temperature_2m_min[0])+'°</a>';
}}).catch(function(){{
  document.getElementById('meteo-accueil').innerHTML='';
}});
var EVT={evt_json};
(function(){{
  var zone=document.getElementById('prochains'); if(!zone) return;
  var ajd=new Date(); ajd.setHours(0,0,0,0);
  var liste=EVT.filter(function(e){{return new Date(e.fin+'T23:59:59')>=ajd;}});
  zone.innerHTML=liste.map(function(e){{
    return '<a class="carte" href="/evenements.html">'+(e.img?'<img src="'+esc(e.img)+'" alt="" loading="lazy">':'<div class="sans-photo">'+e.ini+'</div>')+'<p class="evt-date">'+esc(e.label)+(e.heure?' · '+esc(e.heure):'')+'</p><h3>'+esc(e.nom)+'</h3><p class="ville">'+esc(e.lieu)+'</p></a>';
  }}).join('')||'<p class="note">Aucun événement à venir pour le moment.</p>';
}})();
</script>"""
    ACCUEIL_HTML = accueil_html
    ld_accueil = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebSite", "name": "FrancoPhare", "url": f"{BASE_URL}/",
             "inLanguage": "fr",
             "description": "Commerces et services francophones en Floride : répertoire, carte, événements, immobilier et transport."},
            {"@type": "Organization", "name": "FrancoPhare",
             "url": f"{BASE_URL}/", "logo": f"{BASE_URL}/logo.png",
             "email": CONTACT, "sameAs": [FB_URL, PLAY_URL, APPSTORE_URL]},
        ],
    }
    ecrire("index.html", page(
        "FrancoPhare — Commerces et services francophones en Floride",
        f"FrancoPhare : {len(entreprises)} commerces et services francophones en Floride où l'on vous accueille en français. Carte, événements, immobilier, météo, groupes et journaux.",
        contenu, actif="accueil", json_ld=ld_accueil))
    ACCUEIL_HTML = ""

    # ---------------------------------------------------------- questions fréquentes
    # Réponses vérifiées contre l'app et les données du classeur ; les
    # chiffres sont calculés à chaque génération pour rester exacts.
    def nb_categorie(c):
        return sum(1 for e in entreprises if e["categorie"] == c)
    compte_villes = sorted(
        ((v, sum(1 for e in entreprises if e["ville"] == v)) for v in villes),
        key=lambda x: -x[1])
    principales = ", ".join(v for v, _ in compte_villes[:6])
    def lien_combo(c, v, texte):
        if (c, v) in combo_slug:
            return f'<a href="/services/{combo_slug[(c, v)]}.html">{ech(texte)}</a>'
        return ""
    liens_sante = " · ".join(x for x in [
        lien_combo("SANTÉ", "Hollywood", "Santé francophone à Hollywood"),
        lien_combo("SANTÉ", "Hallandale", "Santé francophone à Hallandale")] if x)
    liens_immo = " · ".join(x for x in [
        lien_combo("IMMOBILIER", "Hollywood", "Courtiers immobiliers francophones à Hollywood"),
        lien_combo("IMMOBILIER", "Miami", "Courtiers immobiliers francophones à Miami")] if x)
    questions = [
        ("Où trouver un garagiste qui parle français en Floride ?",
         f"Dans le répertoire FrancoPhare, la catégorie Automobile regroupe {nb_categorie('AUTOMOBILE')} garages et services automobiles en Floride. Chaque fiche indique la ville, l'adresse et le numéro à appeler, et la carte permet de voir les garages près de vous.",
         f'<a href="/categories/{cat_slug["AUTOMOBILE"]}.html">Garages et automobile francophones en Floride</a> · <a href="/carte.html">La carte des commerces</a>'),
        ("Où trouver un dentiste ou un service de santé en français ?",
         f"La catégorie Santé du répertoire compte {nb_categorie('SANTÉ')} fiches en Floride : dentistes, cliniques et professionnels de la santé. Les fiches où l'accueil en français est confirmé sont signalées dans nos données, et les fiches vérifiées par notre équipe portent le badge « Vérifié ».",
         f'<a href="/categories/{cat_slug["SANTÉ"]}.html">Dentistes et santé francophones en Floride</a>' + (f" · {liens_sante}" if liens_sante else "")),
        ("Comment trouver un courtier immobilier francophone en Floride ?",
         f"Le répertoire FrancoPhare regroupe {nb_categorie('IMMOBILIER')} courtiers et services immobiliers en Floride, notamment à Hollywood, Miami et Boca Raton. Vous pouvez aussi consulter les annonces de propriétés à vendre et à louer entre francophones.",
         f'<a href="/categories/{cat_slug["IMMOBILIER"]}.html">Courtiers immobiliers francophones en Floride</a>' + (f" · {liens_immo}" if liens_immo else "") + ' · <a href="/immobilier.html">Propriétés à vendre et à louer</a>'),
        ("L'application FrancoPhare est-elle gratuite ?",
         "Oui. L'application FrancoPhare est gratuite sur l'App Store et Google Play, sans achat intégré ni abonnement. Le site francophare.com est lui aussi gratuit, et l'inscription d'un commerce au répertoire ne coûte rien.",
         f'<a href="{APPSTORE_URL}" rel="noopener" target="_blank">Télécharger sur l\'App Store</a> · <a href="{PLAY_URL}" rel="noopener" target="_blank">Télécharger sur Google Play</a>'),
        ("Quelles villes de Floride sont couvertes ?",
         f"Le répertoire compte {len(entreprises)} fiches dans {len(villes)} villes de Floride. Les mieux couvertes sont {principales}. La carte montre toutes les entreprises géolocalisées, avec un filtre par rayon autour de vous.",
         '<a href="/carte.html">La carte des commerces</a> · <a href="/repertoire.html">Le répertoire complet</a>'),
        ("Comment réclamer la fiche de mon entreprise ?",
         "Créez votre compte sur francophare.com ou dans l'application FrancoPhare, c'est le même compte. Pour réclamer votre fiche, ouvrez-la dans l'application et touchez « Réclamer » : un code de confirmation de 6 chiffres est envoyé par texto ou par courriel aux coordonnées inscrites sur la fiche. Une fois la fiche liée à votre compte, vous pouvez corriger vos coordonnées et ajouter vos photos.",
         f'<a href="{APPSTORE_URL}" rel="noopener" target="_blank">Télécharger sur l\'App Store</a> · <a href="{PLAY_URL}" rel="noopener" target="_blank">Télécharger sur Google Play</a>'),
        ("Mon commerce n'est pas dans le répertoire. Comment l'ajouter ?",
         f"Dans l'application, ouvrez l'onglet Plus et touchez « Proposer une entreprise, un événement, un bien ». Vous pouvez aussi nous écrire à {CONTACT}. L'ajout est gratuit, et notre équipe vérifie chaque proposition avant publication.",
         f'<a href="mailto:{CONTACT}">{CONTACT}</a>'),
        ("Comment corriger ou retirer une fiche ?",
         f"Si vous avez réclamé votre fiche, vous pouvez la modifier directement dans l'application. Sinon, écrivez-nous à {CONTACT} : nous corrigeons la fiche, et nous la retirons sur simple demande, sans discussion.",
         f'<a href="mailto:{CONTACT}">{CONTACT}</a>'),
        ("FrancoPhare, c'est seulement pour les snowbirds ?",
         "Non. FrancoPhare s'adresse à tous les francophones en Floride : snowbirds, résidents, expatriés et voyageurs. Répertoire de commerces, carte, événements, immobilier, transport de véhicules et journaux en français.",
         '<a href="/repertoire.html">Le répertoire</a> · <a href="/evenements.html">Les événements</a>'),
    ]
    blocs_qr = "".join(
        f"<h2>{ech(q)}</h2><p class=\"qr-reponse\">{ech(r)}</p>"
        + (f"<p class=\"qr-liens\">{liens}</p>" if liens else "")
        for q, r, liens in questions)
    contenu = f"""<h1>Questions fréquentes</h1>
<p class="sous-titre">Les questions que les francophones en Floride nous posent le plus souvent : garagiste, dentiste, courtier, fiche d'entreprise et application.</p>
{blocs_qr}"""
    ld_qr = {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q,
             "acceptedAnswer": {"@type": "Answer", "text": r}}
            for q, r, _ in questions],
    }
    ecrire("questions-frequentes.html", page(
        "Questions fréquentes — commerces francophones en Floride | FrancoPhare",
        "Où trouver un garagiste, un dentiste ou un courtier francophone en Floride ? L'application FrancoPhare est-elle gratuite ? Comment réclamer sa fiche d'entreprise ? Réponses directes.",
        contenu, json_ld=ld_qr))

    ecrire("compte.html", page(
        "Mon compte — FrancoPhare",
        "Connectez-vous à votre compte FrancoPhare, le même que dans l'application, ou créez votre compte gratuitement.",
        construire_compte(), actif="compte"))

    # ---------------------------------------------------------- sitemap
    urls = ["/", "/repertoire.html", "/carte.html", "/evenements.html", "/immobilier.html",
            "/meteo.html", "/groupes.html", "/journaux.html", "/transport.html",
            "/questions-frequentes.html", "/suppression-compte.html"]
    urls += [f"/entreprises/{e['slug']}.html" for e in entreprises]
    urls += [f"/categories/{cat_slug[c]}.html" for c in categories]
    urls += [f"/villes/{vil_slug[v]}.html" for v in villes]
    urls += [f"/immobilier/{a['slug']}.html" for a in annonces]
    urls += [f"/services/{combo_slug[k]}.html" for k in sorted(combos)]
    sm = ('<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          + "".join(f"  <url><loc>{BASE_URL}{u}</loc></url>\n" for u in urls)
          + "</urlset>\n")
    ecrire("sitemap.xml", sm)

    orphelines = nettoyer_orphelines()
    if orphelines:
        print(f"Pages orphelines supprimées : {len(orphelines)}")
        for o in orphelines:
            print(f"  - {o}")

    print(f"Entreprises : {len(entreprises)} pages")
    print(f"Catégories : {len(categories)} pages")
    print(f"Villes : {len(villes)} pages")
    print(f"Pages ville x service : {len(combos)} (3 fiches et +)")
    for (c, v), items in sorted(combos.items(), key=lambda kv: -len(kv[1])):
        print(f"  - {c} à {v} : {len(items)} fiches")
    print(f"Géolocalisées (carte) : {len(points)} épingles")
    print(f"Événements à venir : {len(evenements)} (sur {len(evt)} lignes)")
    print(f"Immobilier : {len(vendre)} à vendre, {len(louer)} à louer")
    print(f"Sitemap : {len(urls)} URL")
    print(f"Avis Google affichés : {sum(1 for e in entreprises if e['lien_google'])} (colonne vide dans le classeur)")

if __name__ == "__main__":
    main()
