#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Génère le site statique FrancoPhare à partir du classeur Google Sheets
« L'incontournable Floride - Données » (le même que l'application).

Usage : python3 generer-site.py
Ne publie RIEN : tout est écrit localement dans le dépôt. Aucun git push ici.

Onglets lus : REPERTOIRE, Evenements, Vendre, Louer.
Pages produites :
  index.html               répertoire (recherche + filtres catégorie / ville)
  entreprises/<slug>.html  une page par entreprise (309)
  categories/<slug>.html   une page par catégorie (15)
  villes/<slug>.html       une page par ville
  carte.html               carte interactive Leaflet + filtre par rayon
  evenements.html          événements à venir seulement
  immobilier.html          annonces Vendre + Louer
  immobilier/<slug>.html   une page par annonce
  sitemap.xml, robots.txt, styles.css
"""
import json
import re
import subprocess
import unicodedata
from datetime import date
from pathlib import Path

SHEET_ID = "1anKxmh6ZXybe7yN3Zo3MiL6XtU6YTjcGFr7nrcXB6GA"
BASE_URL = "https://francophare.com"
FB_URL = "https://www.facebook.com/1511412032058088"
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
.bandeau-app{background:var(--petrole-fonce);color:#eaf4f6}
.bandeau-app .int{max-width:1060px;margin:0 auto;padding:8px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.bandeau-app p{flex:1;min-width:240px;font-size:.92rem}
.bandeau-app strong{color:var(--soleil);font-size:.92rem}
.bandeau-app .btn{background:transparent;border:1.5px solid #fff;color:#fff;padding:6px 12px;font-size:.88rem}
.bandeau-app .btns{display:flex;gap:10px;flex-wrap:wrap}
.btn{display:inline-block;background:var(--petrole);color:#fff;padding:10px 16px;border-radius:8px;
text-decoration:none;font-weight:700;font-size:.95rem}
.btn.soleil{background:#fff;color:var(--petrole-fonce)}
.btn.secondaire{background:#fff;color:var(--petrole);border:2px solid var(--petrole)}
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
.carte img{width:100%;height:150px;object-fit:cover;border-radius:8px;margin-bottom:10px}
.badge{display:inline-block;background:var(--petrole);color:#fff;font-size:.8rem;font-weight:700;
padding:2px 8px;border-radius:20px;margin-left:6px;vertical-align:middle}
.badge.verifie{background:#2e7d32}
.fiche{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:22px}
.fiche .cat{color:var(--soleil);font-weight:700;font-size:.85rem;text-transform:uppercase;letter-spacing:.4px}
.fiche h1{margin-top:4px}
.fiche img.hero{width:100%;max-height:320px;object-fit:cover;border-radius:10px;margin:14px 0}
.fiche dl{display:grid;grid-template-columns:130px 1fr;gap:6px 14px;margin:16px 0}
.fiche dt{color:var(--muted);font-size:.92rem}
.fiche dd{overflow-wrap:anywhere}
.fiche .desc{margin:14px 0;white-space:pre-line}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}
.galerie{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-top:14px}
.galerie img{width:100%;height:130px;object-fit:cover;border-radius:8px}
.liste-liens{list-style:none}
.liste-liens li{margin:8px 0}
.liste-liens a{font-weight:600}
.pilules{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 4px}
.pilules a{background:#fff;border:1px solid var(--bord);border-radius:20px;padding:6px 12px;
text-decoration:none;color:var(--petrole);font-weight:600;font-size:.92rem}
.pilules a:hover{border-color:var(--petrole)}
#carte{height:70vh;min-height:420px;border-radius:12px;border:1px solid var(--bord);z-index:0}
.evt-date{color:var(--petrole);font-weight:700}
footer{background:var(--petrole-fonce);color:#fff;padding:28px 16px;text-align:center;font-size:.92rem}
footer a{color:var(--soleil)}
footer p{margin-top:6px}
@media (max-width:560px){.fiche dl{grid-template-columns:1fr;gap:0}.fiche dt{margin-top:8px}}
"""

def page(titre, description, contenu, actif="", og_image=""):
    og = (f'<meta property="og:image" content="{ech(og_image)}">\n' if og_image else "")
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{ech(titre)}</title>
<meta name="description" content="{ech(description)}">
<meta property="og:title" content="{ech(titre)}">
<meta property="og:description" content="{ech(description)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="FrancoPhare">
{og}<link rel="stylesheet" href="/styles.css">
</head>
<body>
<header class="site"><div class="barre">
<a class="logo" href="/">Franco<span>Phare</span></a>
<nav>
<a href="/" class="{'actif' if actif=='accueil' else ''}">Répertoire</a>
<a href="/carte.html" class="{'actif' if actif=='carte' else ''}">Carte</a>
<a href="/evenements.html" class="{'actif' if actif=='evenements' else ''}">Événements</a>
<a href="/immobilier.html" class="{'actif' if actif=='immobilier' else ''}">Immobilier</a>
</nav></div></header>
<div class="bandeau-app"><div class="int">
<p><strong>Bientôt sur l'App Store et Google Play.</strong> Créez votre compte dans l'application FrancoPhare pour gérer votre fiche.</p>
<div class="btns"><a class="btn" href="{FB_URL}">Suivre FrancoPhare sur Facebook</a></div>
</div></div>
<main>
{contenu}
</main>
<footer>
<p><a href="/suppression-compte.html">Supprimer votre compte FrancoPhare</a> · <a href="https://fredwalt72.github.io/politiques-confidentialite/incontournable-floride.html">Politique de confidentialité</a></p>
<p>Une question, un commerce à proposer ? <a href="mailto:{CONTACT}">{CONTACT}</a></p>
<p>FrancoPhare est une application de <a href="https://fredwalt72.github.io/">Waltzing Technologie</a>, Roberval, Québec, Canada.</p>
</footer>
</body>
</html>
"""

def ecrire(chemin, texte):
    chemin = ROOT / chemin
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")

def carte_entreprise(e):
    img = ""
    if e.get("image"):
        img = f'<img src="{ech(e["image"])}" alt="" loading="lazy">'
    note = f'<p class="note">{ech(e["note"])}</p>' if e.get("note") else ""
    verifie = ' <span class="badge verifie">✓ Vérifié</span>' if e.get("verifie") else ""
    return (f'<a class="carte" href="/entreprises/{e["slug"]}.html">{img}'
            f'<span class="cat">{ech(e["categorie"])}</span>'
            f'<h3>{ech(e["nom"])}{verifie}</h3>'
            f'<p class="ville">{ech(e["ville"])}</p>{note}</a>')

def liens_entreprise(e):
    out = []
    if e.get("tel"):
        out.append(f'<a class="btn" href="{tel_href(e["tel"])}">Appeler {ech(e["tel"])}</a>')
    if e.get("site"):
        out.append(f'<a class="btn secondaire" href="{ech(site_href(e["site"]))}" rel="noopener" target="_blank">Site web</a>')
    if e.get("courriel"):
        out.append(f'<a class="btn secondaire" href="mailto:{ech(e["courriel"])}">Courriel</a>')
    # Avis Google : SEULEMENT si le propriétaire a fourni son lien. Jamais de repli recherche.
    if e.get("lien_google"):
        out.append(f'<a class="btn secondaire" href="{ech(e["lien_google"])}" rel="noopener" target="_blank">Avis Google</a>')
    if e.get("lat") and e.get("lng"):
        out.append(f'<a class="btn secondaire" href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(e["lat"])},{ech(e["lng"])}" rel="noopener" target="_blank">Itinéraire</a>')
    elif e.get("adresse"):
        out.append(f'<a class="btn secondaire" href="https://www.google.com/maps/dir/?api=1&amp;destination={ech(e["adresse"])}" rel="noopener" target="_blank">Itinéraire</a>')
    return "".join(out)

def main():
    _, rep = lire_onglet("REPERTOIRE")
    _, evt = lire_onglet("Evenements")
    _, ven = lire_onglet("Vendre")
    _, lou = lire_onglet("Louer")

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
            "lat": (r.get("Latitude") or "").strip(),
            "lng": (r.get("Longitude") or "").strip(),
            "lien_google": (r.get("Lien Google") or "").strip(),
        })
    for e in entreprises:
        e["slug"] = slugs.unique(e["nom"] + "-" + (e["ville"] or e["categorie"]))

    categories = sorted({e["categorie"] for e in entreprises})
    villes = sorted({e["ville"] for e in entreprises if e["ville"]})
    cat_slug = {c: slugifier(c) for c in categories}
    vil_slug = {v: slugifier(v) for v in villes}
    geo = [e for e in entreprises if e["lat"] and e["lng"]]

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
            lignes.append(f"<dt>Téléphone</dt><dd><a href=\"{tel_href(e['tel'])}\">{ech(e['tel'])}</a></dd>")
        if e["courriel"]:
            lignes.append(f"<dt>Courriel</dt><dd><a href=\"mailto:{ech(e['courriel'])}\">{ech(e['courriel'])}</a></dd>")
        if e["site"]:
            lignes.append(f"<dt>Site web</dt><dd><a href=\"{ech(site_href(e['site']))}\" rel=\"noopener\" target=\"_blank\">{ech(e['site'])}</a></dd>")
        if e["langue"]:
            lignes.append(f"<dt>Langue</dt><dd>{ech(e['langue'])}</dd>")
        verifie = ' <span class="badge verifie">✓ Vérifié</span>' if e["verifie"] else ""
        img = f'<img class="hero" src="{ech(e["image"])}" alt="{ech(e["nom"])}" loading="lazy">' if e["image"] else ""
        desc = f'<p class="desc">{ech(e["note"])}</p>' if e["note"] else ""
        titre = f"{e['nom']} — {e['ville'] or 'Floride'} | FrancoPhare"
        meta = f"{e['nom']}, {e['categorie'].lower()} à {e['ville'] or 'en Floride'} où l'on vous accueille en français. FrancoPhare, le guide des francophones en Floride."
        if e["adresse"]:
            meta = f"{e['nom']}, {e['categorie'].lower()} à {e['ville'] or 'en Floride'} — {e['adresse']}."
        contenu = f"""<p><a href="/">← Répertoire</a> · <a href="/categories/{cat_slug[e['categorie']]}.html">{ech(e['categorie'])}</a></p>
<div class="fiche">
<span class="cat">{ech(e['categorie'])}</span>
<h1>{ech(e['nom'])}{verifie}</h1>
{img}{desc}
<dl>{''.join(lignes)}</dl>
<div class="actions">{liens_entreprise(e)}</div>
</div>"""
        ecrire(f"entreprises/{e['slug']}.html",
              page(titre, meta, contenu, og_image=e["image"]))

    # ---------------------------------------------------------- pages catégorie
    for c in categories:
        items = [e for e in entreprises if e["categorie"] == c]
        items.sort(key=lambda e: (e["ville"], e["nom"]))
        cartes = "".join(carte_entreprise(e) for e in items)
        contenu = f"""<h1>{ech(c)}</h1>
<p class="sous-titre">{len(items)} entreprise(s) où l'on vous accueille en français, en Floride.</p>
<div class="grille">{cartes}</div>"""
        ecrire(f"categories/{cat_slug[c]}.html",
              page(f"{c} en Floride | FrancoPhare",
                   f"{c} en Floride où l'on parle français : {len(items)} adresses du guide FrancoPhare.",
                   contenu))

    # ---------------------------------------------------------- pages ville
    for v in villes:
        items = [e for e in entreprises if e["ville"] == v]
        items.sort(key=lambda e: (e["categorie"], e["nom"]))
        cartes = "".join(carte_entreprise(e) for e in items)
        contenu = f"""<h1>Commerces francophones à {ech(v)}</h1>
<p class="sous-titre">{len(items)} entreprise(s) à {ech(v)}, en Floride, où l'on vous accueille en français.</p>
<div class="grille">{cartes}</div>"""
        ecrire(f"villes/{vil_slug[v]}.html",
              page(f"Commerces francophones à {v} (Floride) | FrancoPhare",
                   f"Commerces et services francophones à {v}, en Floride : {len(items)} adresses du guide FrancoPhare.",
                   contenu))

    # ---------------------------------------------------------- accueil (répertoire)
    opts_cat = "".join(f'<option value="{ech(c)}">{ech(c)}</option>' for c in categories)
    opts_vil = "".join(f'<option value="{ech(v)}">{ech(v)}</option>' for v in villes)
    donnees = [{
        "n": e["nom"], "c": e["categorie"], "v": e["ville"], "s": e["slug"],
        "note": e["note"], "img": e["image"], "vf": e["verifie"],
    } for e in entreprises]
    donnees_json = json.dumps(donnees, ensure_ascii=False)
    contenu = f"""<h1>Répertoire des francophones en Floride</h1>
<p class="sous-titre">{len(entreprises)} entreprises et services où l'on vous accueille en français.</p>
<div class="filtres">
<input type="search" id="q" placeholder="Rechercher un commerce, un service…" aria-label="Rechercher">
<select id="cat" aria-label="Catégorie"><option value="">Toutes les catégories</option>{opts_cat}</select>
<select id="vil" aria-label="Ville"><option value="">Toutes les villes</option>{opts_vil}</select>
</div>
<p class="compteur" id="compteur"></p>
<div class="grille" id="resultats"></div>
<h2>Parcourir par catégorie</h2>
<div class="pilules">{''.join(f'<a href="/categories/{cat_slug[c]}.html">{ech(c)}</a>' for c in categories)}</div>
<h2>Parcourir par ville</h2>
<div class="pilules">{''.join(f'<a href="/villes/{vil_slug[v]}.html">{ech(v)}</a>' for v in villes)}</div>
<script>
var DONNEES = {donnees_json};
var q=document.getElementById('q'), cat=document.getElementById('cat'),
    vil=document.getElementById('vil'), res=document.getElementById('resultats'),
    cpt=document.getElementById('compteur');
function esc(s){{return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
function filtrer(){{
  var t=q.value.trim().toLowerCase();
  var liste=DONNEES.filter(function(e){{
    if(cat.value && e.c!==cat.value) return false;
    if(vil.value && e.v!==vil.value) return false;
    if(t && (e.n+' '+e.c+' '+e.v+' '+(e.note||'')).toLowerCase().indexOf(t)<0) return false;
    return true;
  }});
  cpt.textContent=liste.length+' résultat(s)';
  res.innerHTML=liste.map(function(e){{
    return '<a class="carte" href="/entreprises/'+e.s+'.html">'
      +(e.img?'<img src="'+esc(e.img)+'" alt="" loading="lazy">':'')
      +'<span class="cat">'+esc(e.c)+'</span>'
      +'<h3>'+esc(e.n)+(e.vf?' <span class="badge verifie">✓ Vérifié</span>':'')+'</h3>'
      +'<p class="ville">'+esc(e.v)+'</p>'
      +(e.note?'<p class="note">'+esc(e.note)+'</p>':'')+'</a>';
  }}).join('');
}}
[q,cat,vil].forEach(function(el){{el.addEventListener('input',filtrer);}});
filtrer();
</script>"""
    ecrire("index.html", page(
        "FrancoPhare — Le guide des francophones en Floride",
        f"Répertoire de {len(entreprises)} commerces et services francophones en Floride : restauration, santé, immobilier, construction et plus. FrancoPhare, le guide des francophones en Floride.",
        contenu, actif="accueil"))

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
<select id="ville-centre" aria-label="Ville de départ"><option value="">Toute la Floride</option>{opts_vil_carte}</select>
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
        "Carte des commerces francophones en Floride | FrancoPhare",
        f"Carte interactive de {len(points)} commerces et services francophones en Floride, avec filtre par rayon. FrancoPhare.",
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
        img = f'<img src="{ech(e["image"])}" alt="" loading="lazy">' if e["image"] else ""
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
<p class="sous-titre">{len(evenements)} événement(s) francophones et à ne pas manquer, en Floride.</p>
<div class="grille">{''.join(blocs)}</div>"""
    ecrire("evenements.html", page(
        "Événements francophones en Floride | FrancoPhare",
        f"Événements à venir en Floride pour les francophones : {len(evenements)} sorties, spectacles et festivals. FrancoPhare.",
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
        img = f'<img src="{ech(a["photos"][0])}" alt="" loading="lazy">' if a["photos"] else ""
        p = prix_fmt(a["prix"], a["unite"])
        meta = " · ".join(x for x in [
            a["ville"], f"{a['chambres']} ch." if a["chambres"] else "",
            "55 ans et +" if a["plus55"] else ""] if x)
        return (f'<a class="carte" href="/immobilier/{a["slug"]}.html">{img}'
                f'<span class="cat">{ech(p) if p else "Prix sur demande"}</span>'
                f'<h3>{ech(a["nom"])}</h3><p class="ville">{ech(meta)}</p></a>')

    contenu = f"""<h1>Immobilier</h1>
<p class="sous-titre">Annonces de la communauté francophone en Floride : à vendre et à louer.</p>
<h2>À vendre ({len(vendre)})</h2>
<div class="grille">{''.join(carte_annonce(a) for a in vendre)}</div>
<h2>À louer ({len(louer)})</h2>
<div class="grille">{''.join(carte_annonce(a) for a in louer)}</div>"""
    ecrire("immobilier.html", page(
        "Immobilier francophone en Floride — à vendre et à louer | FrancoPhare",
        f"Immobilier en Floride pour les francophones : {len(vendre)} propriété(s) à vendre et {len(louer)} à louer. FrancoPhare.",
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
            lignes.append(f"<dt>Téléphone</dt><dd><a href=\"{tel_href(a['tel'])}\">{ech(a['tel'])}</a></dd>")
        if a["courriel"]:
            lignes.append(f"<dt>Courriel</dt><dd><a href=\"mailto:{ech(a['courriel'])}\">{ech(a['courriel'])}</a></dd>")
        galerie = ""
        if len(a["photos"]) > 1:
            galerie = '<div class="galerie">' + "".join(
                f'<img src="{ech(u)}" alt="" loading="lazy">' for u in a["photos"][1:]) + "</div>"
        hero = f'<img class="hero" src="{ech(a["photos"][0])}" alt="{ech(a["nom"])}" loading="lazy">' if a["photos"] else ""
        actions = []
        if a["tel"]:
            actions.append(f'<a class="btn" href="{tel_href(a["tel"])}">Appeler</a>')
        if a["courriel"]:
            actions.append(f'<a class="btn secondaire" href="mailto:{ech(a["courriel"])}">Écrire au propriétaire</a>')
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
            f"{a['nom']} ({kind_lib.lower()}) en Floride : {a['desc'][:140]}" if a["desc"] else f"{a['nom']} ({kind_lib.lower()}) en Floride. FrancoPhare.",
            contenu, og_image=a["photos"][0] if a["photos"] else ""))

    # ---------------------------------------------------------- sitemap
    urls = ["/", "/carte.html", "/evenements.html", "/immobilier.html",
            "/suppression-compte.html"]
    urls += [f"/entreprises/{e['slug']}.html" for e in entreprises]
    urls += [f"/categories/{cat_slug[c]}.html" for c in categories]
    urls += [f"/villes/{vil_slug[v]}.html" for v in villes]
    urls += [f"/immobilier/{a['slug']}.html" for a in annonces]
    sm = ('<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          + "".join(f"  <url><loc>{BASE_URL}{u}</loc></url>\n" for u in urls)
          + "</urlset>\n")
    ecrire("sitemap.xml", sm)

    print(f"Entreprises : {len(entreprises)} pages")
    print(f"Catégories : {len(categories)} pages")
    print(f"Villes : {len(villes)} pages")
    print(f"Géolocalisées (carte) : {len(points)} épingles")
    print(f"Événements à venir : {len(evenements)} (sur {len(evt)} lignes)")
    print(f"Immobilier : {len(vendre)} à vendre, {len(louer)} à louer")
    print(f"Sitemap : {len(urls)} URL")
    print(f"Avis Google affichés : {sum(1 for e in entreprises if e['lien_google'])} (colonne vide dans le classeur)")

if __name__ == "__main__":
    main()
