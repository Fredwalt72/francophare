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
FB_URL = "https://www.facebook.com/profile.php?id=61597213340240"
PLAY_URL = "https://play.google.com/store/apps/details?id=com.waltzingtech.francophare"
APPSTORE_URL = "https://apps.apple.com/ca/app/francophare/id6844812009"

# Titres en langage client (phase 2 SEO, 2026-12-17) : catégorie du classeur
# -> (titre de la page catégorie, libellé métier pour les titres de fiches).
# Les URL des catégories ne changent pas (slug de la catégorie d'origine).
CAT_CLIENT = {
    "ANIMAUX": ("Services pour animaux francophones en Floride", "services pour animaux"),
    "AUTOMOBILE": ("Garages et automobile francophones en Floride", "garage et automobile"),
    "BEAUTÉ & COIFFURE": ("Beauté et coiffure francophones en Floride", "beauté et coiffure"),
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
    "FINANCIERS & JURIDIQUES": ("Avocats, comptables et services financiers francophones en Floride", "services financiers et juridiques"),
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
    "BEAUTÉ & COIFFURE": ("Beauté et coiffure", "francophones"),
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
    "FINANCIERS & JURIDIQUES": ("Avocats, comptables et services financiers", "francophones"),
    "TRANSPORT": ("Location et transport", "francophones"),
    "TRANSPORTS & VR": ("Transport de véhicules et VR", "francophones"),
    "VOYAGES": ("Agences de voyages", "francophones"),
}

def cat_ville(categorie):
    """(libellé pluriel, accord) ; repli générique si catégorie nouvelle."""
    return CAT_VILLE.get((categorie or "").strip().upper(),
                         ((categorie or "").strip().capitalize(), "francophones"))

# Mots que les gens tapent vraiment dans la recherche.
# (compteur du 2026-12-25 : « restaurant » 44 fois, 0 résultat, parce que
# la catégorie s'appelle RESTAURATION). La recherche du répertoire cherche
# aussi dans ces mots, par préfixe de 4-5 lettres.
#
# Correction du 2026-12-30 (Frédéric) : les mots de MÉTIER ne vont plus à
# toute la catégorie. Avant, « assurance » sortait les 45 fiches Services
# financiers et juridiques (avocats et comptables compris) et Bell & Lyons
# arrivait 34e. Maintenant : MOTS_CLES ne contient que les mots vrais pour
# (presque) toutes les fiches de la catégorie, et REGLES_METIER ajoute les
# mots du vrai métier de chaque fiche, d'après son nom, sa note et son site.
# Même logique dans l'app (src/lib/business.js, motsClesFiche).
MOTS_CLES = {
    "ANIMAUX": "animal animaux chien chat",
    "AUTOMOBILE": "automobile auto voiture",
    "BEAUTÉ & COIFFURE": "beauté",
    "CONSTRUCTION & RÉNOVATION": "construction rénovation entrepreneur travaux",
    "DIVERS": "services divers",
    "ENTRETIEN": "entretien",
    "HÉBERGEMENT": "hébergement location chambre séjour",
    "IMMOBILIER": "immobilier courtier agent condo propriété vente achat maison",
    "LOISIRS": "loisirs activités",
    "MAISON": "maison décoration meubles",
    "MÉDIAS": "média journal radio télévision",
    "RESTAURATION": "restaurant restaurants resto restauration manger repas cuisine",
    "SANTÉ": "santé soins",
    "FINANCIERS & JURIDIQUES": "finance financier juridique services financiers",
    "TRANSPORT": "transport location voiture",
    "TRANSPORTS & VR": "transport véhicule vr remorque roulotte",
    "VOYAGES": "voyage voyages agence billets croisière",
}

# (motif cherché dans nom + note + site, sans accents, mots ajoutés)
REGLES_METIER = [
    # Services financiers et juridiques
    (r"insurance|assurance|insure|vitalsurance|sonomad|medicflorid|bell & lyons|intergroupe|yes oui care|place for ins|gallagher|rivard",
     "assurance assureur courtier assurance habitation"),
    (r"\blaw\b|avocat|attorney|legal|lawyer|concepcionlaw|avocat-international|francis boyer|galaxy title",
     "avocat avocats juridique droit"),
    (r"accounting|\bcpa\b|comptable|fiducial|tax firm|snowbird taxes|taxes de jeu|lbea|preparation d.impots|planification fiscale|galaxy title",
     "comptable comptabilité impôts taxes fiscalité"),
    (r"mortgage|hypotheque|hypothecaire|gualandi|stephanie hou",
     "hypothèque hypothécaire prêt courtier hypothécaire refinancement"),
    (r"\bbank\b|banque|desjardins|natbank|\brbc\b",
     "banque bancaire"),
    (r"notaire|notary", "notaire"),
    (r"title|titre", "agent de titre immobilier closing"),
    # Santé
    (r"dental|dentaire|dentiste|smiles|family dental",
     "dentiste dentaire dents clinique dentaire"),
    (r"medical|clinique|clinic|medecin|docteur|\bdr\b|health|wellness|sante",
     "médecin clinique santé médical"),
    (r"eye|optometr|vision|lunettes", "optométriste yeux vision lunettes"),
    (r"physio|physiotherapie", "physiothérapie physio"),
    (r"chiro", "chiropraticien chiropracteur chiro"),
    (r"massage", "massage massothérapie"),
    (r"pharmacie|pharmacy", "pharmacie pharmacien"),
    (r"acupuncture", "acupuncture"),
    (r"hypnosis|hypnose|energetique|energy", "hypnose soins énergétiques"),
    (r"ortho", "orthopédie orthopédique"),
    # Beauté
    (r"hair|salon de coiffure|salon paris|salon rouge|coiffure|coiffeur|coiffeuse|divine hair|gauthier salon",
     "coiffeur coiffeuse coiffure salon cheveux"),
    (r"manucure|pedicure|ongles|nails|doigts de fee",
     "ongles manucure pédicure"),
    (r"spa|wellness|guinot|esthetique|skin",
     "spa esthétique esthéticienne soins visage"),
    # Construction et rénovation
    (r"plumbing|plombier|plomberie", "plombier plomberie chauffe-eau"),
    (r"electric|electrique|b-gelec|electricien", "électricien électricité"),
    (r"roofing|toiture|roof", "toiture couvreur toit"),
    (r"painter|painting|peinture|peintre", "peinture peintre"),
    (r"climatisation|cooling|\bac\b|air condition", "climatisation air climatisé chauffage"),
    (r"handyman|reparations|renofix|fix llc", "handyman réparations entretien maison"),
    (r"architect", "architecte architecture"),
    (r"countertop|comptoirs|armoires", "armoires cuisine"),
    (r"window|fenetre|bath|bain|design|drywall|gypse",
     "rénovation intérieur design"),
    # Automobile
    (r"auto|garage|repair|mecanique|workshop|automotive",
     "garage mécanique réparation auto"),
    (r"tires|pneu", "pneus pneu"),
    (r"concessionnaire|dealer|voitures de luxe|exotiques",
     "concessionnaire vente auto occasion"),
    (r"immatriculation|plaques|titre|tag man",
     "immatriculation plaques titre enregistrement"),
    # Entretien
    (r"cleaning|nettoyage|menage|clean", "nettoyage ménage entretien ménager"),
    (r"pest|termites|extermin", "exterminateur termites insectes"),
    (r"grass|turf|gazon|pelouse", "pelouse gazon synthétique"),
    (r"piscine|pool", "piscine entretien piscine"),
    # Animaux
    (r"animal hosp|pet medical|veterinaire|vet\b",
     "vétérinaire clinique vétérinaire animaux"),
    (r"dog training|dressage", "dressage chien éducation canine"),
    (r"pet care|gardiennage|fetch", "gardiennage animaux pension chien chat"),
    (r"toilettage|grooming", "toilettage"),
    # Hébergement
    (r"hotel|hotels", "hôtel hébergement"),
    (r"motel", "motel hébergement"),
    (r"condo|rental|location|vacation|village|resort|mobile home|parc de vr",
     "location condo hébergement séjour maison mobile"),
    # Loisirs
    (r"boat|bateau|ponton|croisiere|charter|fishing|peche|everglades|excursion|tours|visite|miami off road|la belle miami|open miami",
     "bateau excursion pêche croisière location bateau visite"),
    (r"golf", "golf"),
    (r"museum|musee|gardens|jardin|cirque|theatre|spectacle|club|alliance|academy|ecole|francais",
     "activités culture visite école français"),
    # Restauration
    (r"bakery|boulangerie|patisserie|brioche|croissan|valentine|atelier monnier|delices|j'adore|lily paris|maison valentine",
     "boulangerie pâtisserie pain croissant"),
    (r"cafe|coffee", "café"),
    (r"pizza", "pizza"),
    (r"crepes|crepe", "crêpes"),
    (r"ice cream|glace", "crème glacée glace"),
    (r"smoked meat|poutine|cantine|traiteur|quebecois",
     "québécois poutine traiteur"),
    (r"brewing|microbrasserie|biere", "microbrasserie bière"),
    # Immobilier : location/gestion seulement si la fiche le dit
    (r"location|gestion|rental|property management|properties",
     "location gestion locative"),
]

def _sans_accents(texte):
    t = unicodedata.normalize("NFKD", texte or "")
    return "".join(c for c in t if not unicodedata.combining(c)).lower()

def mots_cles(categorie, nom="", note="", site=""):
    cle = (categorie or "").strip().upper()
    mots = [MOTS_CLES.get(cle, "")]
    foin = _sans_accents(f"{nom} {note} {site}")
    for motif, ajout in REGLES_METIER:
        if re.search(motif, foin):
            mots.append(ajout)
    return " ".join(m for m in mots if m).strip()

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

COORD_RE = re.compile(r"^-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?$")

def nom_affichage(r):
    """Même displayName que l'application (src/lib/business.js)."""
    n = (r.get("Name") or "").strip()
    if n and not COORD_RE.match(n):
        return n
    note = (r.get("Note") or "").strip()
    if note:
        return note
    courriel = (r.get("Courriel") or "").strip()
    if "@" in courriel:
        return courriel.split("@")[0]
    return (r.get("Ville") or "").strip() or "Commerce"

def fiche_ids_app(lignes):
    """Mêmes ficheId que l'application : businessId + assignerIds sur
    TOUTES les lignes du REPERTOIRE, dans l'ordre du classeur,
    doublons départagés par -2, -3… (src/lib/business.js)."""
    vus = {}
    ids = []
    for r in lignes:
        base = "sheet-" + (slugifier(nom_affichage(r) + " " + (r.get("Ville") or ""))
                           if (nom_affichage(r) or (r.get("Ville") or "").strip())
                           else "commerce")
        # slugifier retombe sur « sans-nom » si vide ; l'app retombe
        # sur « commerce » seulement si nom+ville donnent un slug vide.
        if base == "sheet-sans-nom":
            base = "sheet-commerce"
        n = vus.get(base, 0) + 1
        vus[base] = n
        ids.append(base if n == 1 else f"{base}-{n}")
    return ids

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
.titre-section{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin:28px 0 12px}
.titre-section h2{margin:0}
.titre-section .btn{padding:8px 14px;font-size:.95rem}
.photo-bandeau{position:relative;display:block}
.bandeau-vendu{position:absolute;left:-4px;right:-4px;top:38%;background:#c0392b;color:#fff;font-weight:800;letter-spacing:3px;text-align:center;padding:6px 0;transform:rotate(-6deg);font-size:1.1rem;border-radius:4px}
.bascule-immobilier{display:flex;gap:12px;margin:16px 0 2px}
.bascule-immobilier button{flex:1;padding:16px 10px;font-size:1.15rem;font-weight:800;border-radius:12px;border:2px solid var(--petrole);background:#fff;color:var(--petrole-fonce);cursor:pointer}
.bascule-immobilier button.actif{background:var(--petrole);color:#fff}
.badges-annonce .phare{position:absolute;top:8px;right:8px;z-index:2;width:40px;height:40px;border-radius:50%;background:#fff;padding:3px;box-shadow:0 1px 5px rgba(0,0,0,.35)}
.badges-annonce .verifie-pastille{position:absolute;top:8px;left:8px;z-index:2;background:#1a7f4b;color:#fff;font-weight:800;font-size:.82rem;padding:5px 10px;border-radius:999px;box-shadow:0 1px 5px rgba(0,0,0,.35)}
.sous-titre{color:var(--muted);margin-bottom:18px}
.filtres{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0}
.filtres input,.filtres select{font:inherit;padding:10px 12px;border:1px solid var(--bord);
border-radius:8px;background:#fff;min-width:0}
.filtres input[type=search]{flex:1;min-width:200px}
/* Barre de recherche du répertoire bien visible sur téléphone
   (demande de Frédéric, 2026-12-29) : gros bloc encadré pétrole,
   champs hauts et lisibles, séparé des catégories en dessous. */
.recherche-repertoire{background:#fff;border:3px solid var(--petrole);border-radius:16px;
padding:14px;box-shadow:0 6px 20px rgba(7,66,79,.22);margin:18px 0 22px;gap:12px}
.recherche-repertoire input[type=search],.recherche-repertoire select{
font-size:1.15rem;padding:16px 14px;border:2.5px solid var(--petrole);
border-radius:12px;min-height:60px;color:var(--texte);background:#fff}
.recherche-repertoire input[type=search]{flex:2 1 260px;font-weight:600}
.recherche-repertoire input[type=search]::placeholder{color:#3d5459;opacity:1}
.recherche-repertoire select{flex:1 1 190px;font-weight:700;color:var(--petrole-fonce)}
.recherche-repertoire input[type=search]:focus,.recherche-repertoire select:focus{
outline:3px solid var(--soleil);outline-offset:1px}
@media (max-width:640px){.recherche-repertoire{flex-direction:column}
.recherche-repertoire input[type=search],.recherche-repertoire select{width:100%;flex:none}}
.compteur{color:var(--muted);font-size:.95rem;margin:6px 0 14px}
.info-ville{background:#E1EEF0;border:1px solid var(--petrole);border-radius:12px;padding:12px 16px;margin:6px 0 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.info-ville p{flex:1;min-width:220px;font-weight:700;color:var(--petrole-fonce)}
.info-ville button{font:inherit;cursor:pointer;border:0}
.grille{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.carte{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:16px 18px;
text-decoration:none;color:inherit;display:block}
.carte:hover{border-color:var(--petrole)}
.carte h3{color:var(--petrole-fonce);font-size:1.08rem;line-height:1.3}
.carte .cat{color:var(--soleil);font-weight:700;font-size:.82rem;text-transform:uppercase;letter-spacing:.4px}
.carte .ville{color:var(--muted);font-size:.95rem}
.carte .note{font-size:.95rem;margin-top:6px}
/* Cartes d'entreprises : description coupée à 2 lignes (demande de Frédéric, 2026-12-30) ; texte complet sur la fiche. */
a.carte .note{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-clamp:2;overflow:hidden}
.carte img{width:100%;height:150px;object-fit:contain;background:#fff;border-radius:8px;margin-bottom:10px}
.hero-photo{position:relative;border-radius:12px;overflow:hidden;margin:6px 0 4px;min-height:340px;display:flex}
.liens-discrets{text-align:center;color:var(--muted);font-size:.9rem;margin:14px 0 0}
.liens-discrets a{color:var(--petrole);font-weight:600}
.btn-facebook{display:inline-flex;align-items:center;gap:8px;background:#1877f2;color:#fff!important;text-decoration:none;font-weight:700;padding:9px 16px;border-radius:999px;margin:4px 0 10px}
.btn-facebook:hover{background:#166fe5}
.btn-facebook svg{width:18px;height:18px;fill:#fff;flex:none}
.hero-photo>img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.hero-texte{position:relative;flex:1;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;padding:26px 16px;background:linear-gradient(rgba(6,54,66,.05),rgba(6,54,66,.45));color:#fff}
.hero-texte h1{color:#fff;font-size:2rem;margin:0 0 8px;text-shadow:0 2px 10px rgba(0,0,0,.5)}
.hero-texte .sous{background:rgba(6,54,66,.72);border-radius:10px;padding:8px 14px;max-width:560px}
/* Accueil : même barre que le répertoire (.recherche-repertoire).
   Deux champs côte à côte comme au répertoire, bouton Rechercher
   en dessous pleine largeur dans le même bloc (2027-01-01). */
.hero-recherche{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);
width:calc(100% + 32px);margin:16px 0 0}
.hero-recherche input[type=search],.hero-recherche select{width:100%;min-width:0;flex:none}
@media (max-width:640px){.hero-recherche{grid-template-columns:minmax(0,1fr)}}
.hero-recherche .btn{grid-column:1/-1;width:100%;font-size:1.15rem;font-weight:700;padding:16px 22px;border:2.5px solid var(--petrole);border-radius:12px;min-height:60px;cursor:pointer}
.hero-texte .carte-banniere{margin-top:16px;text-align:left;background:rgba(10,92,110,.72);border:1px solid rgba(255,255,255,.35);backdrop-filter:blur(3px)}
.hero-chips{display:flex;gap:8px;flex-wrap:wrap;justify-content:center;margin-top:14px}
.hero-chips a{background:#fff;color:var(--petrole-fonce);text-decoration:none;font-weight:600;padding:8px 13px;border-radius:999px;box-shadow:0 2px 8px rgba(0,0,0,.18)}
.hero-chips a .n{background:var(--petrole);color:#fff;border-radius:999px;padding:1px 8px;margin-left:5px;font-size:.85em}
.grille-app{display:grid;grid-template-columns:repeat(5,1fr);gap:10px}
@media (max-width:640px){.grille-app{gap:6px}.tuile-app{padding:10px 1px;min-width:0}.tuile-app .ic{width:38px;height:38px;font-size:19px;border-radius:11px}.tuile-app .lb{font-size:clamp(.48rem,2.3vw,.68rem);letter-spacing:-.04em}.hero-texte h1{font-size:1.45rem}}
@media (max-width:360px){.tuile-app .ic{width:34px;height:34px;font-size:17px}}
.defile{display:flex;gap:14px;overflow-x:auto;padding-bottom:10px;scroll-snap-type:x mandatory}
.defile .carte{flex:0 0 270px;scroll-snap-align:start}
/* Bandeau des entreprises pionnières (demande de Frédéric, 2027-01-01) :
   miniatures qui passent de gauche à droite, petit logo pionnier sur
   chacune, clic vers la fiche. CSS seul, pause au survol. */
.bandeau-pionnieres{overflow:hidden;margin:6px 0 2px}
.bandeau-pionnieres .piste{display:flex;gap:14px;width:max-content;animation:pionnieres 36s linear infinite;will-change:transform;padding:4px 0 10px}
.bandeau-pionnieres:hover .piste,.bandeau-pionnieres:focus-within .piste{animation-play-state:paused}
@keyframes pionnieres{from{transform:translateX(0)}to{transform:translateX(-50%)}}
.mini-pionniere{flex:0 0 150px;background:#fff;border:1px solid var(--bord);border-radius:12px;padding:10px;text-decoration:none;color:var(--texte);box-shadow:0 1px 3px rgba(7,65,79,.08);position:relative}
.mini-pionniere img.photo{width:100%;height:92px;object-fit:cover;border-radius:8px;display:block;margin:0}
.mini-pionniere .sans-photo{height:92px;display:flex;align-items:center;justify-content:center;border-radius:8px;background:var(--petrole);color:#fff;font-size:1.8rem;font-weight:800}
.mini-pionniere .logo-pionnier{position:absolute;top:4px;right:4px;width:30px;height:30px;border-radius:50%;box-shadow:0 0 0 2px #fff,0 1px 4px rgba(0,0,0,.35);margin:0}
.mini-pionniere .nom{display:block;margin-top:8px;font-weight:700;font-size:.88rem;line-height:1.25;color:var(--petrole-fonce)}
.mini-pionniere .ville{display:block;font-size:.8rem;color:var(--muted);margin-top:2px}
@media (prefers-reduced-motion:reduce){.bandeau-pionnieres{overflow-x:auto}.bandeau-pionnieres .piste{animation:none}}
.tuile-app{background:#fff;border:1px solid var(--bord);border-radius:12px;padding:12px 4px;text-align:center;text-decoration:none;color:var(--texte);display:block;box-shadow:0 1px 3px rgba(7,65,79,.08);min-width:0}
.tuile-app .ic{display:flex;align-items:center;justify-content:center;width:44px;height:44px;border-radius:12px;background:#E1EEF0;font-size:22px;margin:0 auto 5px}
.tuile-app .lb{display:block;font-weight:600;font-size:.9rem;white-space:nowrap}
/* Répertoire et Carte en évidence à l'accueil (2026-12-25, demande de Frédéric) */
.grille-principale{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-bottom:14px}
.tuile-principale{border-radius:16px;padding:26px 14px;text-align:center;text-decoration:none;display:block;box-shadow:0 4px 14px rgba(7,65,79,.22)}
.tuile-principale.repertoire{background:var(--petrole-fonce);color:#fff}
.tuile-principale.carte-tuile{background:var(--soleil);color:var(--petrole-fonce)}
.tuile-principale .ic{display:flex;align-items:center;justify-content:center;width:72px;height:72px;border-radius:18px;background:rgba(255,255,255,.22);font-size:38px;margin:0 auto 10px}
.tuile-principale .lb{display:block;font-weight:800;font-size:1.45rem;line-height:1.15}
.tuile-principale .st{display:block;margin-top:6px;font-size:.95rem;opacity:.92}
@media (max-width:640px){.grille-principale{gap:10px}.tuile-principale{padding:20px 8px}.tuile-principale .ic{width:60px;height:60px;font-size:32px}.tuile-principale .lb{font-size:1.2rem}.tuile-principale .st{font-size:.82rem}}
.carte-banniere{display:block;background:var(--petrole);color:#fff;text-decoration:none;border-radius:12px;padding:18px;margin:14px 0 4px}
.carte-banniere .cb-titre{display:block;font-size:1.25rem;font-weight:800;margin-bottom:4px}
.carte-banniere .cb-texte{display:block;opacity:.92}
.carte-banniere .cb-cta{display:inline-block;margin-top:10px;background:var(--soleil);color:var(--petrole-fonce);font-weight:700;padding:8px 14px;border-radius:8px}
.badge{display:inline-flex;align-items:center;gap:5px;white-space:nowrap;background:var(--petrole);color:#fff;font-size:.8rem;font-weight:700;
padding:4px 10px 4px 7px;border-radius:20px;margin-left:6px;vertical-align:middle;line-height:1}
.badge.verifie{background:#2e7d32}
.badge.pionnier{background:#E8A33D;color:#3a2703}
.badge.pionnier img{width:16px;height:16px;flex:none;display:block;margin:0;border-radius:50%;box-shadow:0 0 0 1.5px #fff}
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
.epingle{width:26px;height:26px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.45);box-sizing:border-box;position:relative}
.epingle::after{content:"";position:absolute;top:50%;left:50%;width:9px;height:9px;margin:-4.5px 0 0 -4.5px;border-radius:50%;background:#fff}
.epingle.verifiee{background:#2e9e4f}
.epingle.autre{background:#0A5C6E}
.legende-carte{display:flex;gap:18px;flex-wrap:wrap;margin:8px 0;font-size:.92rem;color:var(--texte)}
.legende-carte span{display:inline-flex;align-items:center;gap:7px}
.legende-carte .pastille{width:16px;height:16px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.4);box-sizing:border-box;flex:none}
.legende-carte .pastille.verifiee{background:#2e9e4f}
.legende-carte .pastille.autre{background:#0A5C6E}
.evt-date{color:var(--petrole);font-weight:700}
footer{background:var(--petrole-fonce);color:#fff;padding:28px 16px;text-align:center;font-size:.92rem}
footer a{color:var(--soleil)}
footer p{margin-top:6px}
@media (max-width:560px){.fiche dl{grid-template-columns:1fr;gap:0}.fiche dt{margin-top:8px}}
.bandeau-defilant{background:var(--soleil);color:#20303a;overflow:hidden;white-space:nowrap}
.bandeau-defilant .piste{display:inline-flex;gap:56px;padding:6px 0;animation:defile 30s linear infinite;will-change:transform}
.bandeau-defilant .seg{display:inline-flex;align-items:center;gap:8px;font-size:.92rem;font-weight:600}
.bandeau-defilant .seg img{width:28px;height:28px;border-radius:50%;object-fit:cover;box-shadow:0 0 0 1.5px #fff}
@keyframes defile{from{transform:translateX(0)}to{transform:translateX(-50%)}}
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
.compte-carte textarea{width:100%;font:inherit;padding:12px;border:1px solid var(--bord);border-radius:8px;background:#fff;resize:vertical}
.compte-carte textarea:focus{outline:2px solid var(--petrole);outline-offset:1px}
.compte-carte .btn.secondaire{background:#fff;color:var(--petrole);border:2px solid var(--petrole)}
.compte-carte h3{color:var(--petrole-fonce);margin:18px 0 6px;font-size:1.02rem}
.compte-resultats{list-style:none;margin-top:10px}
.compte-resultats li{border:1px solid var(--bord);border-radius:10px;padding:10px 12px;margin:8px 0}
.compte-resultats .nom{font-weight:700;color:var(--petrole-fonce)}
.compte-resultats .meta{color:var(--muted);font-size:.9rem}
.compte-resultats button{font:inherit;font-weight:700;color:var(--petrole);background:none;border:0;cursor:pointer;padding:6px 0 0;text-decoration:underline}
.compte-photos{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:10px;margin-top:10px}
.compte-photos figure{border:1px solid var(--bord);border-radius:10px;padding:6px;text-align:center}
.compte-photos img{width:100%;height:100px;object-fit:contain;background:#fff;border-radius:6px}
.compte-photos figcaption{font-size:.85rem;color:var(--muted)}
.compte-photos button{font:inherit;font-weight:600;color:#B3261E;background:none;border:0;cursor:pointer;padding:4px}
.compte-choix{display:flex;flex-wrap:wrap;gap:10px;margin-top:6px}
.compte-choix button{flex:1 1 auto;font:inherit;font-weight:600;padding:11px;border:1px solid var(--bord);border-radius:10px;background:#fff;color:var(--texte);cursor:pointer}
.compte-choix button.actif{background:var(--petrole);border-color:var(--petrole);color:#fff}
.compte-progression{height:8px;background:var(--bord);border-radius:4px;overflow:hidden;margin:8px 0 14px}
.compte-progression div{height:100%;background:var(--soleil,#E8A33D);width:50%;transition:width .2s}
.compte-statut{font-weight:700;color:var(--petrole-fonce);font-size:.9rem}
.compte-actions{display:flex;flex-wrap:wrap;gap:14px;margin-top:6px}
.compte-actions button{font:inherit;font-weight:700;color:var(--petrole);background:none;border:0;cursor:pointer;padding:4px 0;text-decoration:underline}
.compte-actions button.danger{color:#B3261E}
.certification-plein{position:fixed;inset:0;background:rgba(8,42,54,.74);display:flex;align-items:center;justify-content:center;z-index:80;padding:18px}
.certification-plein[hidden]{display:none}
.certification-plein .carte{background:#fff;color:var(--texte);max-width:480px;width:100%;border-radius:14px;padding:24px;box-shadow:0 12px 40px rgba(0,0,0,.3)}
.certification-plein h2{margin-top:0}
.certification-plein .btn{width:100%;border:0;cursor:pointer;text-align:center;margin-top:14px;font-size:1rem}
.certification-plein .btn.annuler{background:#fff;color:var(--petrole);border:2px solid var(--petrole)}
.reclamer-bouton{display:block;margin-top:16px;background:var(--soleil);color:#20303a;font-weight:800;font-size:1.05rem;text-align:center;text-decoration:none;padding:16px 18px;border-radius:12px}
.reclamer-bouton:hover,.reclamer-bouton:focus-visible{filter:brightness(1.05)}
/* Micro-interactions (demande de Frédéric, 2026-12-31) : CSS seul,
   aucune librairie, transform/opacity seulement, téléphone d'abord.
   Soulèvement au survol (souris seulement), enfoncement au toucher. */
.tuile-principale,.tuile-app,.carte-section,a.carte,.btn,.btn-facebook,
.reclamer-bouton,.cats-boutons button,.hero-chips a,.pilules a{
-webkit-tap-highlight-color:transparent;
transition:transform .2s ease,opacity .2s ease,background-color .2s ease,
color .2s ease,border-color .2s ease}
.tuile-principale .ic,.tuile-app .ic{transition:transform .25s ease}
@media (hover:hover) and (pointer:fine){
.tuile-principale:hover{transform:translateY(-4px) scale(1.01);
box-shadow:0 10px 24px rgba(7,65,79,.28)}
.tuile-principale:hover .ic{transform:scale(1.08) rotate(-3deg)}
.tuile-app:hover,.carte-section:hover{transform:translateY(-3px);
box-shadow:0 8px 18px rgba(7,65,79,.16);border-color:var(--petrole)}
.tuile-app:hover .ic{transform:scale(1.12)}
a.carte:hover{transform:translateY(-3px);
box-shadow:0 10px 22px rgba(7,65,79,.16)}
.btn:hover,.btn-facebook:hover,.reclamer-bouton:hover{transform:translateY(-1px);
box-shadow:0 6px 14px rgba(7,65,79,.25)}
.cats-boutons button:hover{transform:translateY(-1px)}
.hero-chips a:hover,.pilules a:hover{transform:translateY(-2px)}}
.tuile-principale:active,.tuile-app:active,.carte-section:active{
transform:scale(.97)}
a.carte:active{transform:scale(.99)}
.btn:active,.btn-facebook:active,.reclamer-bouton:active{
transform:translateY(1px) scale(.98);box-shadow:none}
.cats-boutons button:active{transform:scale(.94)}
.cats-boutons button.actif{transform:scale(1.04)}
.hero-chips a:active,.pilules a:active{transform:scale(.95)}
.tuile-principale:focus-visible,.tuile-app:focus-visible,
.carte-section:focus-visible,a.carte:focus-visible,.btn:focus-visible,
.btn-facebook:focus-visible,.cats-boutons button:focus-visible{
outline:3px solid var(--soleil);outline-offset:2px}
@media (prefers-reduced-motion:reduce){
.tuile-principale,.tuile-app,.carte-section,a.carte,.btn,.btn-facebook,
.reclamer-bouton,.cats-boutons button,.hero-chips a,.pilules a,
.tuile-principale .ic,.tuile-app .ic{transition:none}
.tuile-principale:hover,.tuile-app:hover,.carte-section:hover,
a.carte:hover,.btn:hover,.btn-facebook:hover,.reclamer-bouton:hover,
.cats-boutons button:hover,.cats-boutons button.actif,
.hero-chips a:hover,.pilules a:hover,
.tuile-principale:active,.tuile-app:active,.carte-section:active,
a.carte:active,.btn:active,.btn-facebook:active,.reclamer-bouton:active,
.cats-boutons button:active,.hero-chips a:active,.pilules a:active,
.tuile-principale:hover .ic,.tuile-app:hover .ic{transform:none}}

/* Message d'accueil Facebook (2027-01-01) : carte au centre, site
   visible derrière, une visite sur trois. */
.fp-accueil-fb{position:fixed;inset:0;z-index:90;display:flex;align-items:center;
justify-content:center;padding:20px;background:rgba(6,54,66,.45)}
.fp-accueil-fb .carte-fb{background:#fff;border-radius:18px;max-width:420px;width:100%;
padding:26px 22px 18px;text-align:center;box-shadow:0 18px 50px rgba(0,0,0,.35)}
.fp-accueil-fb h2{margin:0 0 8px;color:var(--petrole-fonce);font-size:1.45rem;line-height:1.25}
.fp-accueil-fb p{margin:0 0 18px;color:var(--texte)}
.fp-accueil-fb .suivre{display:block;background:#1877f2;color:#fff;font-weight:800;
font-size:1.1rem;text-decoration:none;padding:16px 18px;border-radius:12px}
.fp-accueil-fb .suivre:hover{background:#166fe5}
.fp-accueil-fb .pas-suivre{display:block;width:100%;margin-top:8px;background:none;border:0;
font:inherit;color:var(--muted);padding:10px;cursor:pointer}
"""

CSS_V = hashlib.md5(CSS.encode("utf-8")).hexdigest()[:8]

# Bandeau défilant : alimenté par l'onglet Config du classeur, exactement
# comme l'application (annexion site <-> app, 2026-12-03).
# Message plein écran « Allons-y ! » à l'ouverture : retiré le 2026-12-25
# sur demande de Frédéric ; ne pas le remettre à la synchro.
BANDEAU_HTML = ""

# Mesure d'audience sans bandeau (2026-12-24) : Google Analytics et le
# bandeau de consentement sont retirés. Reste le compteur anonyme en
# totaux (2026-12-23) : pages vues, clics importants et termes de
# recherche interne comptés en totaux seulement, sans cookie, sans
# identifiant, sans adresse IP conservée, sans suivi entre pages.
COMPTEUR_HTML = """<script>
(function(){
  try{localStorage.removeItem('fp_consentement_analytics');}catch(e){}
  var URL_COMPTEUR='https://compteur-francophare.fredwalt.workers.dev/compter';
  function envoyer(evt){
    try{
      var corps=JSON.stringify(evt);
      if(navigator.sendBeacon&&navigator.sendBeacon(URL_COMPTEUR,new Blob([corps],{type:'text/plain'})))return;
      fetch(URL_COMPTEUR,{method:'POST',body:corps,keepalive:true,headers:{'Content-Type':'text/plain'}}).catch(function(){});
    }catch(e){}
  }
  // Recherche interne comptée en totaux dans le compteur anonyme :
  // terme, zone et nombre de résultats, sans lien avec le visiteur.
  window.fpMesurerRecherche=function(terme,nombre,zone){
    terme=String(terme||'').trim().toLowerCase().slice(0,100);
    if(terme.length<3)return;
    var evt={type:'recherche',terme:terme};
    if(typeof nombre==='number'&&isFinite(nombre))evt.nombre=Math.max(0,Math.round(nombre));
    if(zone)evt.zone=String(zone).slice(0,50);
    envoyer(evt);
  };
  // Clic sur une pastille de catégorie du répertoire, compté en
  // totaux : sert à trier les catégories par les visites d'hier.
  window.fpMesurerCategorie=function(categorie){
    if(categorie)envoyer({type:'categorie',categorie:String(categorie).slice(0,60)});
  };
  envoyer({type:'vue',page:location.pathname});
  // Signal « engagé » (2027-01-02, rebond façon Google) : UN seul
  // événement si la page reste visible 10 secondes. Page cachée
  // avant = rien. Aucun cookie, rien conservé sur l'appareil.
  var engageEnvoye=false,engageDepuis=null,engageTimer=null;
  function engageVerifier(){
    if(engageEnvoye)return;
    if(document.hidden){engageDepuis=null;return;}
    if(engageDepuis===null)engageDepuis=Date.now();
    var reste=10000-(Date.now()-engageDepuis);
    if(reste<=0){engageEnvoye=true;envoyer({type:'engage'});return;}
    engageTimer=setTimeout(engageVerifier,reste);
  }
  document.addEventListener('visibilitychange',function(){
    if(engageTimer){clearTimeout(engageTimer);engageTimer=null;}
    engageVerifier();
  });
  engageVerifier();
  // Presence « en ligne » anonyme (2026-12-28, allégé 2026-12-29) : ping aux 5 minutes pendant
  // que la page est visible, aucun cookie, rien conserve sur l'appareil.
  setInterval(function(){if(!document.hidden)envoyer({type:'ping'});},300000);
  document.addEventListener('click',function(ev){
    var a=ev.target&&ev.target.closest?ev.target.closest('a[href]'):null;
    if(!a)return;
    var href=a.getAttribute('href')||'';
    var clic=null;
    if(href.indexOf('tel:')===0)clic='telephone';
    else if(href.indexOf('mailto:')===0)clic='courriel';
    else if(href.indexOf('play.google.com')!==-1||href.indexOf('apps.apple.com')!==-1)clic='boutique';
    else if(href.indexOf('google.com/maps')!==-1||href.indexOf('maps.google')!==-1)clic='itineraire';
    if(clic)envoyer({type:'clic',clic:clic});
  },true);
})();
</script>
"""

# Message d'accueil « Suivez-nous sur Facebook » (décidé avec Frédéric
# le 2027-01-01) : carte au centre, pas plein écran, aux visites
# 1, 4, 7... (une sur trois). Compteur de visites gardé sur
# l'appareil seulement (localStorage), une visite = une session.
# « Suivez-nous » ouvre Facebook dans un nouvel onglet et le message
# ne revient plus jamais ; « Ne pas suivre » ferme et laisse entrer.
ACCUEIL_FB_HTML = """<script>
(function(){
  try{
    if(localStorage.getItem('fp_fb_suivi'))return;
    var visites=parseInt(localStorage.getItem('fp_visites')||'0',10)||0;
    if(!sessionStorage.getItem('fp_session')){
      sessionStorage.setItem('fp_session','1');
      visites+=1;
      localStorage.setItem('fp_visites',String(visites));
    }
    if((visites-1)%3!==0)return;
    setTimeout(function(){
      var fond=document.createElement('div');
      fond.className='fp-accueil-fb';
      fond.innerHTML='<div class="carte-fb" role="dialog" aria-label="Suivez FrancoPhare sur Facebook">'
        +'<h2>La Floride en français, chaque jour</h2>'
        +'<p>Suivez FrancoPhare sur Facebook : événements, nouveautés et entreprises francophones près de vous.</p>'
        +'<a class="suivre" href="__FB_URL__" target="_blank" rel="noopener">Suivez-nous sur Facebook</a>'
        +'<button class="pas-suivre" type="button">Ne pas suivre</button></div>';
      document.body.appendChild(fond);
      fond.querySelector('.suivre').addEventListener('click',function(){
        try{localStorage.setItem('fp_fb_suivi','1');}catch(e){}
        fond.remove();
      });
      fond.querySelector('.pas-suivre').addEventListener('click',function(){fond.remove();});
      fond.addEventListener('click',function(ev){if(ev.target===fond)fond.remove();});
    },1200);
  }catch(e){}
})();
</script>
""".replace("__FB_URL__", FB_URL)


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



def page(titre, description, contenu, actif="", og_image="", json_ld=None):
    if not og_image:
        og_image = f"{BASE_URL}/partage.jpg"
    og = f'<meta property="og:image" content="{ech(og_image)}">\n'
    if og_image.endswith("partage.jpg"):
        og += ('<meta property="og:image:width" content="1200">\n'
               '<meta property="og:image:height" content="630">\n')
    og += '<meta name="twitter:card" content="summary_large_image">\n'
    boutiques = ""
    # Accueil épuré (2026-12-25, « trop d'encombrement ») : pas de bandeau
    # app en haut de l'accueil ; les liens boutiques et Facebook vivent en
    # une ligne discrète dans le contenu d'accueil. Correction de Frédéric
    # le 2026-12-26 : le bandeau défilant, lui, reste sur l'accueil — c'est
    # le message plein écran à l'ouverture qu'il voulait enlever.
    # Les autres pages gardent les deux bandeaux.
    bandeaux = BANDEAU_HTML
    if actif != "accueil":
        bandeaux = (f'{BANDEAU_HTML}<div class="bandeau-app"><div class="int">'
                    f"<p><strong>Disponible sur l'App Store et Google Play.</strong> "
                    f"Créez votre compte sur le site ou dans l'application "
                    f"FrancoPhare : c'est le même compte.</p>"
                    f'<div class="btns">{boutiques}<a class="btn" href="{FB_URL}">'
                    f"Suivez-nous sur Facebook</a></div></div></div>")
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
{bandeaux}
<main>
{contenu}
</main>
<footer>
<p><a class="btn-facebook" href="{FB_URL}" rel="noopener" target="_blank"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 21v-7h2.4l.4-3h-2.8V9.1c0-.9.3-1.5 1.6-1.5h1.3V4.9c-.3 0-1.1-.1-2-.1-2 0-3.4 1.2-3.4 3.5V11H8.5v3H11v7h2.5z"/></svg>Suivez-nous sur Facebook</a></p>
<p><a href="/questions-frequentes.html">Questions fréquentes</a> · <a href="/suppression-compte.html">Supprimer votre compte FrancoPhare</a> · <a href="https://fredwalt72.github.io/politiques-confidentialite/incontournable-floride.html">Politique de confidentialité</a></p>
<p>Une question, un commerce à proposer ? <a href="mailto:{CONTACT}">{CONTACT}</a></p>
<p>FrancoPhare est une application de <a href="https://fredwalt72.github.io/">Waltzing Technologie</a>, Roberval, Québec, Canada.</p>
</footer>
<script>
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
{COMPTEUR_HTML}{ACCUEIL_FB_HTML}</body>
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

def a_photo(e):
    # Vraie photo/logo seulement : les silhouettes grises et les
    # initiales sur fond pétrole comptent comme « sans photo ».
    img = e.get("image") or ""
    return bool(img) and "/silhouettes/" not in img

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
    # Phase 2 « site full fonctionnel » (2026-12-18) : même parcours
    # entreprise que l'application — vérification du numéro par texto
    # (Worker existant, aucun secret dans le site), passage en compte
    # entreprise (signal « entreprise », validation par l'équipe),
    # réclamation de fiche par code aux coordonnées DE LA FICHE
    # (Worker), « Mes fiches », modification avec certification
    # (collection modifications, approbation avant publication) et
    # photos Storage photos-fiches/{uid}/ (1 ordinaire, 5 Pionnier).
    # Les fiches sont relues du classeur public comme l'application
    # (gviz) : aucune coordonnée nouvelle n'est exposée par le site,
    # et le ficheId est calculé exactement comme l'app.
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
<p class="compte-note" id="compte-demande-fiche" hidden></p>
<button type="button" class="btn deconnexion" id="compte-deconnexion">Se déconnecter</button>
<p class="compte-erreur" id="compte-erreur-connecte" role="alert" hidden></p>
</div>

<div id="zone-confirmation-courriel" class="compte-carte" hidden>
<h2>✉️ Confirme ton courriel</h2>
<p class="compte-note" id="confirmation-courriel-texte">On t'a envoyé un courriel avec un lien de confirmation. Clique le lien pour confirmer ton adresse. Tant que ce n'est pas fait, tu ne peux pas passer en compte entreprise ni proposer d'événement, de bien ou de transport.</p>
<button type="button" class="btn" id="confirmation-courriel-renvoyer">Renvoyer le courriel de confirmation</button>
<button type="button" class="compte-lien" id="confirmation-courriel-verifier">J'ai cliqué le lien, vérifier</button>
<p class="compte-erreur" id="confirmation-courriel-erreur" role="alert" hidden></p>
<p class="compte-succes" id="confirmation-courriel-succes" role="status" hidden></p>
</div>

<div id="zone-verif-tel" class="compte-carte" hidden>
<h2>📱 Vérifier mon numéro</h2>
<div id="verif-tel-verifie" hidden>
<p class="compte-succes" id="verif-tel-confirme"></p>
<button type="button" class="compte-lien" id="verif-tel-changer">Changer de numéro</button>
</div>
<div id="verif-tel-saisie">
<p class="compte-note">Un numéro vérifié par texto est requis pour passer en compte entreprise, comme dans l'application.</p>
<label for="verif-tel-numero">Numéro de téléphone</label>
<input id="verif-tel-numero" type="tel" autocomplete="tel" placeholder="418 555 1517">
<button type="button" class="btn" id="verif-tel-texto">Recevoir mon code par texto</button>
<button type="button" class="compte-lien" id="verif-tel-appel">Pas de texto ? Recevoir un appel vocal</button>
</div>
<div id="verif-tel-code" hidden>
<p class="compte-note" id="verif-tel-code-texte"></p>
<label for="verif-tel-code-saisie">Code reçu</label>
<input id="verif-tel-code-saisie" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="10">
<button type="button" class="btn" id="verif-tel-confirmer">Confirmer le code</button>
<button type="button" class="compte-lien" id="verif-tel-renvoyer">Renvoyer un code</button>
<button type="button" class="compte-lien" id="verif-tel-modifier">Modifier le numéro</button>
</div>
<p class="compte-erreur" id="verif-tel-erreur" role="alert" hidden></p>
<p class="compte-succes" id="verif-tel-succes" role="status" hidden></p>
</div>

<div id="zone-passer-entreprise" class="compte-carte" hidden>
<h2>🏢 Passe en compte entreprise</h2>
<p class="compte-note">Pour réclamer et gérer la fiche de ton entreprise, il faut un compte entreprise : numéro de téléphone vérifié par texto, courriel obligatoire, puis validation par notre équipe. Le courriel sert à t'avertir quand ton compte est validé.</p>
<label for="passer-entreprise-courriel">Courriel de l'entreprise (obligatoire)</label>
<input id="passer-entreprise-courriel" type="email" autocomplete="email" maxlength="200" required>
<button type="button" class="btn" id="passer-entreprise-bouton">Passer mon compte en entreprise</button>
<p class="compte-erreur" id="passer-entreprise-erreur" role="alert" hidden></p>
</div>

<div id="zone-espace-entreprise" class="compte-carte" hidden>
<h2>🏢 Espace entreprise</h2>
<p class="compte-note" id="espace-entreprise-statut"></p>
<div id="zone-fiche-cible" hidden>
<h3>🔑 Ta fiche est gardée</h3>
<p class="compte-note" id="fiche-cible-texte"></p>
<button type="button" class="btn" id="reclamer-fiche-cible" hidden>Réclamer ma fiche</button>
</div>
<div id="zone-reclamer" hidden>
<h3>🔑 Réclamer ma fiche</h3>
<p class="compte-note">Cherche ton entreprise dans le répertoire. Si ton compte entreprise est validé, ta fiche gardée et tes coordonnées correspondent à la fiche, la réclamation se fait sans code supplémentaire. Sinon, un code de confirmation est envoyé par texto au numéro de la fiche ou par courriel à l'adresse de la fiche.</p>
<label for="recherche-fiche">Nom de ton entreprise</label>
<input id="recherche-fiche" type="search" placeholder="Rechercher ton entreprise…">
<ul class="compte-resultats" id="resultats-fiche"></ul>
<p class="compte-erreur" id="recherche-fiche-erreur" role="alert" hidden></p>
<div id="panneau-reclamation" hidden>
<h3 id="reclamation-titre">⚡ Réclamation automatique</h3>
<p class="compte-note" id="reclamation-texte"></p>
<button type="button" class="btn" id="reclamation-texto" hidden></button>
<button type="button" class="btn" id="reclamation-courriel" hidden></button>
<button type="button" class="btn" id="reclamation-manuelle-bouton" hidden>Envoyer ma demande</button>
<button type="button" class="compte-lien" id="reclamation-manuelle-lien" hidden>Ni l'un ni l'autre ne fonctionne ? Demander la validation manuelle</button>
<div id="reclamation-code-zone" hidden>
<label for="reclamation-code">Code reçu (6 chiffres)</label>
<input id="reclamation-code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6">
<button type="button" class="btn" id="reclamation-confirmer">Confirmer le code</button>
<button type="button" class="btn secondaire" id="reclamation-renvoyer">Renvoyer le code</button>
</div>
<p class="compte-erreur" id="reclamation-erreur" role="alert" hidden></p>
<p class="compte-succes" id="reclamation-succes" role="status" hidden></p>
</div>
</div>
<div id="zone-mes-fiches" hidden>
<h3>🏪 Mes fiches</h3>
<div id="mes-fiches-liste"><p class="compte-note">Chargement de tes fiches…</p></div>
<div id="mes-modifications"></div>
</div>
<div id="zone-inscrire-entreprise" hidden>
<h3>🏢 Inscrire une entreprise</h3>
<p class="compte-note">Inscris un commerce au répertoire : il paraîtra après validation de notre équipe.</p>
<button type="button" class="btn" id="inscrire-entreprise-bouton">Inscrire une entreprise</button>
</div>
</div>

<div id="zone-modifier" class="compte-carte" hidden>
<h2 id="modifier-titre">Modifier ma fiche</h2>
<p class="compte-note">Tes modifications paraîtront dans le répertoire après approbation par notre équipe, comme dans l'application.</p>
<form id="form-modifier" novalidate>
<label for="modif-adresse">Adresse</label>
<input id="modif-adresse" type="text" maxlength="200">
<label for="modif-telephone">Téléphone</label>
<input id="modif-telephone" type="tel" maxlength="40">
<label for="modif-courriel">Courriel</label>
<input id="modif-courriel" type="email" maxlength="200">
<label for="modif-site">Site Internet</label>
<input id="modif-site" type="text" maxlength="300" placeholder="exemple.ca">
<label for="modif-heures">Heures d'ouverture</label>
<input id="modif-heures" type="text" maxlength="200">
<label for="modif-lien-google">Lien Google</label>
<input id="modif-lien-google" type="text" maxlength="1000">
<label for="modif-description">Description</label>
<textarea id="modif-description" rows="6" maxlength="2000"></textarea>
<h3>Photos de la fiche</h3>
<p class="compte-note" id="modifier-photos-note"></p>
<div class="compte-photos" id="modifier-photos"></div>
<input id="modifier-photo-fichier" type="file" accept="image/jpeg,image/png,image/webp,image/heic" hidden>
<button type="button" class="btn secondaire" id="modifier-photo-changer">Changer la photo</button>
<button type="button" class="btn secondaire" id="modifier-photo-ajouter" hidden>Ajouter une photo</button>
<p class="compte-erreur" id="modifier-photo-erreur" role="alert" hidden></p>
<button type="submit" class="btn" id="modifier-envoyer">Envoyer pour approbation</button>
<button type="button" class="compte-lien" id="modifier-annuler">Annuler</button>
</form>
<p class="compte-erreur" id="modifier-erreur" role="alert" hidden></p>
<p class="compte-succes" id="modifier-succes" role="status" hidden></p>
</div>


<div id="zone-proposer" class="compte-carte" hidden>
<h2>📣 Proposer</h2>
<p class="compte-note">Chaque proposition est relue par notre équipe avant d'être ajoutée au guide, comme dans l'application. Rien n'est publié sans validation.</p>
<h3>🎟️ Un événement</h3>
<p class="compte-note">Une activité, un spectacle, une sortie à annoncer à la communauté.</p>
<button type="button" class="btn secondaire" data-proposer="evenement">Proposer un événement</button>
<h3>🏠 Un bien immobilier</h3>
<p class="compte-note">Une propriété à vendre ou à louer en Floride.</p>
<button type="button" class="btn secondaire" data-proposer="bien">Proposer un bien immobilier</button>
<h3>🚗 Transport de véhicules</h3>
<p class="compte-note">Jumelage sans enchères, remorques seulement, aucun prix affiché : ton nom et ton téléphone ne sont jamais affichés publiquement. Un numéro vérifié est requis.</p>
<button type="button" class="btn secondaire" data-proposer="transport-offre">J'ai de la place pour transporter un véhicule</button>
<button type="button" class="btn secondaire" data-proposer="transport-demande">Je veux faire transporter mon véhicule</button>
</div>

<div id="zone-formulaire-proposition" class="compte-carte" hidden>
<h2 id="form-prop-titre">Proposer</h2>
<p class="compte-note" id="form-prop-intro"></p>
<p class="compte-note" id="form-prop-progression"></p>
<div class="compte-progression"><div id="form-prop-barre"></div></div>
<p class="compte-note" id="form-prop-limite" hidden></p>
<form id="form-proposition" novalidate>
<div id="form-prop-etape1"></div>
<div id="form-prop-etape2" hidden>
<div id="form-prop-photos-zone">
<h3 id="form-prop-photos-titre">Photos</h3>
<p class="compte-note" id="form-prop-photos-note"></p>
<div class="compte-photos" id="form-prop-photos"></div>
<input id="form-prop-photo-fichier" type="file" accept="image/jpeg,image/png,image/webp,image/heic" hidden>
<button type="button" class="btn secondaire" id="form-prop-photo-ajouter">Ajouter des photos</button>
<p class="compte-erreur" id="form-prop-photo-erreur" role="alert" hidden></p>
</div>
<div id="form-prop-contact-zone"></div>
</div>
<p class="compte-erreur" id="form-prop-erreur" role="alert" hidden></p>
<p class="compte-succes" id="form-prop-succes" role="status" hidden></p>
<button type="button" class="btn" id="form-prop-continuer">Continuer</button>
<button type="submit" class="btn" id="form-prop-envoyer" hidden>Envoyer ma proposition</button>
<button type="button" class="compte-lien" id="form-prop-retour-etape" hidden>← Retour à l'étape 1</button>
<button type="button" class="compte-lien" id="form-prop-annuler">Annuler</button>
</form>
</div>

<div id="zone-mes-propositions" class="compte-carte" hidden>
<h2>📋 Mes propositions</h2>
<div id="mes-propositions-liste"><p class="compte-note">Chargement de tes propositions…</p></div>
<p class="compte-erreur" id="mes-propositions-erreur" role="alert" hidden></p>
<p class="compte-succes" id="mes-propositions-succes" role="status" hidden></p>
</div>

<div id="zone-mes-annonces-transport" class="compte-carte" hidden>
<h2>🚗 Mes annonces transport</h2>
<div id="mes-annonces-transport-liste"><p class="compte-note">Chargement de tes annonces…</p></div>
<p class="compte-erreur" id="mes-annonces-transport-erreur" role="alert" hidden></p>
<p class="compte-succes" id="mes-annonces-transport-succes" role="status" hidden></p>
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
<p class="compte-note">Entreprise ? Crée d'abord ton compte, vérifie ton numéro par texto ci-dessus après connexion, puis passe en compte entreprise : même parcours que dans l'application.</p>
<p class="compte-erreur" id="inscription-erreur" role="alert" hidden></p>
</div>
<p class="compte-note">Tes informations restent les tiennes : un compte connecté ne voit que ses propres informations et sa propre fiche. <a href="https://fredwalt72.github.io/politiques-confidentialite/incontournable-floride.html">Politique de confidentialité</a></p>
</div>
</div>

<div class="certification-plein" id="certification" role="dialog" aria-label="Certification" hidden>
<div class="carte">
<h2>Certification</h2>
<p>Je certifie que les informations de cette fiche sont exactes, qu'elles concernent bien mon entreprise et que je suis autorisé à les publier.</p>
<button type="button" class="btn" id="certification-certifier">Je certifie</button>
<button type="button" class="btn annuler" id="certification-annuler">Annuler</button>
</div>
</div>

<script type="module">
import { initializeApp } from "https://www.gstatic.com/firebasejs/10.14.1/firebase-app.js";
import { getAuth, onAuthStateChanged, createUserWithEmailAndPassword,
  signInWithEmailAndPassword, signOut, sendPasswordResetEmail, sendEmailVerification,
  GoogleAuthProvider, signInWithPopup }
  from "https://www.gstatic.com/firebasejs/10.14.1/firebase-auth.js";
import { getFirestore, doc, getDoc, setDoc, updateDoc, deleteDoc,
  collection, query, where, getDocs, addDoc, serverTimestamp }
  from "https://www.gstatic.com/firebasejs/10.14.1/firebase-firestore.js";
import { getStorage, ref, uploadBytes, getDownloadURL, deleteObject }
  from "https://www.gstatic.com/firebasejs/10.14.1/firebase-storage.js";

const app = initializeApp(__FIREBASE_CONFIG__);
const auth = getAuth(app);
auth.languageCode = "fr";
const db = getFirestore(app);
const storage = getStorage(app);
const $ = (id) => document.getElementById(id);
const URL_WORKER = "https://verification-tel-francophare.fredwalt.workers.dev";
const SHEET_ID = "1anKxmh6ZXybe7yN3Zo3MiL6XtU6YTjcGFr7nrcXB6GA";

let utilisateur = null;
let profil = null;
let fichesPromise = null;
let mesReclamations = [];
let ficheChoisie = null;
let canalActif = null;
let ficheEnModification = null;
let photosModif = [];
let photosNouvelles = new Set();
let changementsEnAttente = null;
let numeroEnVerification = "";
let canalVerification = "sms";

function montrer(id, texte) {
  const el = $(id);
  el.textContent = texte || "";
  el.hidden = !texte;
}
function echapper(s) {
  return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function occuper(id, oui, texte) {
  const b = $(id);
  b.disabled = oui;
  if (texte) b.textContent = texte;
}

// ---------- logique reprise de l'application (mêmes règles) ----------
function sansAccents(s) {
  return String(s || "").normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase();
}
function slugId(parts) {
  const txt = (parts || []).map((p) => String(p || "").trim()).filter(Boolean).join(" ");
  return sansAccents(txt).replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}
const COORD_RE = /^-?\\d+(\\.\\d+)?\\s*,\\s*-?\\d+(\\.\\d+)?$/;
function displayName(b) {
  const n = (b["Name"] || "").trim();
  if (n && !COORD_RE.test(n)) return n;
  const note = (b["Note"] || "").trim();
  if (note) return note;
  const courriel = (b["Courriel"] || "").trim();
  if (courriel && courriel.includes("@")) return courriel.split("@")[0];
  return (b["Ville"] || "").trim() || "Commerce";
}
function businessId(b) {
  if (!b) return "";
  if (b._id) return b._id;
  return "sheet-" + (slugId([displayName(b), b["Ville"]]) || "commerce");
}
function photosFiche(b) {
  if (!b) return [];
  const brutes = [b["Image"] || b["Lien Image"], b["Image 2"], b["Image 3"],
    b["Image 4"], b["Image 5"]].map((u) => String(u || "").trim()).filter(Boolean);
  return [...new Set(brutes)].slice(0, 5);
}
function valeursActuellesFiche(b) {
  const photos = photosFiche(b);
  const propre = (v) => String(v == null ? "" : v).trim();
  return {
    adresse: propre(b["Adresse"]), telephone: propre(b["Téléphone"]),
    courriel: propre(b["Courriel"]), site: propre(b["Site Internet"]),
    heures: propre(b["Heures"]), description: propre(b["Note"]),
    photoUrl: photos[0] || "", photos, lienGoogle: propre(b["Lien Google"]),
  };
}
const CHAMPS_MODIFICATION = ["adresse", "telephone", "courriel", "site",
  "heures", "description", "photoUrl", "lienGoogle", "photos"];
const LONGUEURS_MAX = { adresse: 200, telephone: 40, courriel: 200, site: 300,
  heures: 200, description: 2000, photoUrl: 1000, lienGoogle: 1000 };
const LIBELLES_CHAMPS = { adresse: "Adresse", telephone: "Téléphone",
  courriel: "Courriel", site: "Site Internet", heures: "Heures d'ouverture",
  description: "Description", photoUrl: "Photo", lienGoogle: "Lien Google",
  photos: "Photos de la fiche" };
function assurerHttps(valeur) {
  const v = String(valeur == null ? "" : valeur).trim();
  if (/^https:\\/\\//i.test(v)) return v;
  if (/^http:\\/\\//i.test(v)) return "https://" + v.slice(7);
  if (!/^[a-z][a-z0-9+.-]*:/i.test(v) && !/\\s/.test(v) && v.includes(".")) {
    return "https://" + v;
  }
  return v;
}
function construireModification(actuelles, saisies) {
  const avant = actuelles || {};
  const changements = {};
  for (const cle of CHAMPS_MODIFICATION) {
    if (!(cle in saisies) || cle === "photos") continue;
    let valeur = String(saisies[cle] == null ? "" : saisies[cle]).trim();
    if ((cle === "site" || cle === "photoUrl" || cle === "lienGoogle") && valeur) {
      valeur = assurerHttps(valeur);
    }
    const max = LONGUEURS_MAX[cle];
    if (valeur.length > max) {
      return { ok: false, erreur: LIBELLES_CHAMPS[cle] + " est trop long : " + max + " caractères maximum." };
    }
    if (cle === "photoUrl" && valeur && !/^https:\\/\\//i.test(valeur)) {
      return { ok: false, erreur: "L'adresse de la photo doit commencer par https://." };
    }
    if (cle === "courriel" && valeur && !/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(valeur)) {
      return { ok: false, erreur: "Ce courriel n'a pas l'air valide." };
    }
    if (cle === "site" && valeur && !/^https:\\/\\//i.test(valeur)) {
      return { ok: false, erreur: "L'adresse du site doit commencer par https://." };
    }
    if (cle === "lienGoogle" && valeur && !/^https:\\/\\//i.test(valeur)) {
      return { ok: false, erreur: "Le lien Google doit commencer par https://." };
    }
    if (valeur !== String(avant[cle] == null ? "" : avant[cle]).trim()) {
      changements[cle] = valeur;
    }
  }
  if ("photos" in saisies) {
    const nettoyees = [];
    for (const entree of saisies.photos) {
      let url = String(entree == null ? "" : entree).trim();
      if (!url) continue;
      url = assurerHttps(url);
      if (url.length > 1000) {
        return { ok: false, erreur: "Une adresse de photo est trop longue : 1000 caractères maximum." };
      }
      if (!/^https:\\/\\//i.test(url)) {
        return { ok: false, erreur: "L'adresse d'une photo doit commencer par https://." };
      }
      if (!nettoyees.includes(url)) nettoyees.push(url);
    }
    if (nettoyees.length > 5) {
      return { ok: false, erreur: "Trop de photos sur la fiche : 5 maximum." };
    }
    const avantPhotos = Array.isArray(avant.photos) ? avant.photos : [];
    if (JSON.stringify(nettoyees) !== JSON.stringify(avantPhotos)) {
      changements.photos = nettoyees;
      changements.photoUrl = nettoyees[0] || "";
    }
  }
  if (Object.keys(changements).length === 0) {
    return { ok: false, erreur: "Aucun changement : les valeurs sont identiques à la fiche actuelle." };
  }
  return { ok: true, changements };
}
function nanpValide(dix) { return /^[2-9]\\d{2}[2-9]\\d{6}$/.test(dix); }
function normaliserNumero(saisie) {
  const brut = String(saisie || "").trim();
  if (!brut) return { ok: false, erreur: "Écris ton numéro de téléphone." };
  let s = brut.replace(/[^\\d+]/g, "").replace(/(?!^)\\+/g, "");
  if (s.startsWith("00")) s = "+" + s.slice(2);
  if (s.startsWith("+")) {
    const chiffres = s.slice(1);
    if (!/^[1-9]\\d{7,14}$/.test(chiffres)) {
      return { ok: false, erreur: "Ce numéro n'est pas valide. Écris-le au complet, avec l'indicatif du pays." };
    }
    if (chiffres.length === 11 && chiffres.startsWith("1") && !nanpValide(chiffres.slice(1))) {
      return { ok: false, erreur: "Ce numéro nord-américain n'est pas valide. Vérifie l'indicatif régional." };
    }
    return { ok: true, e164: "+" + chiffres };
  }
  const chiffres = s.replace(/\\D/g, "");
  if (chiffres.length === 10) {
    if (!nanpValide(chiffres)) {
      return { ok: false, erreur: "Ce numéro n'est pas valide. Vérifie l'indicatif régional (ex. 418 555 1517)." };
    }
    return { ok: true, e164: "+1" + chiffres };
  }
  if (chiffres.length === 11 && chiffres.startsWith("1")) {
    if (!nanpValide(chiffres.slice(1))) {
      return { ok: false, erreur: "Ce numéro nord-américain n'est pas valide. Vérifie l'indicatif régional." };
    }
    return { ok: true, e164: "+" + chiffres };
  }
  return { ok: false, erreur: "Écris un numéro complet : indicatif régional + numéro (ex. 418 555 1517)." };
}
function masquerNumero(e164) {
  const s = String(e164 || "");
  if (!s) return "";
  const fin = s.slice(-4);
  if (s.startsWith("+1")) return "+1 ••• ••• " + fin;
  return s.slice(0, 3) + " ••• " + fin;
}
function chiffresNumero(brut) {
  let s = String(brut || "").replace(/\\D/g, "");
  if (s.length === 11 && s.startsWith("1")) s = s.slice(1);
  return s;
}
function courrielValide(brut) {
  return /^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(String(brut || "").trim());
}
function canauxDisponibles(telFiche, courrielFiche) {
  const canaux = [];
  if (chiffresNumero(telFiche).length === 10) canaux.push("texto");
  if (courrielValide(courrielFiche)) canaux.push("courriel");
  return canaux;
}
function masquerTelephone(brut) {
  const chiffres = chiffresNumero(brut);
  if (chiffres.length < 4) return "";
  return "••• ••• " + chiffres.slice(-4);
}
function masquerCourriel(brut) {
  const s = String(brut || "").trim();
  const arobase = s.indexOf("@");
  if (arobase < 1 || arobase === s.length - 1) return "";
  return s.charAt(0) + "•••@" + s.slice(arobase + 1);
}
function messageErreurVerification(code) {
  switch (code) {
    case "non-configure": return "La vérification par texto n'est pas encore activée. Réessaie plus tard.";
    case "reseau": return "Pas de connexion Internet. Réessaie quand le réseau revient.";
    case "numero-invalide": return "Ce numéro n'a pas pu recevoir de code. Vérifie-le et réessaie.";
    case "code-invalide": return "Ce code n'est pas le bon. Vérifie le message reçu et réessaie.";
    case "code-expire": return "Ce code a expiré. Demande un nouveau code.";
    case "trop-essais": return "Trop d'essais pour le moment. Attends quelques minutes avant de redemander un code.";
    case "trop-envois": return "Trop d'envois de codes pour aujourd'hui. Réessaie demain.";
    case "jeton-invalide": return "Ta session a expiré. Reconnecte-toi, puis réessaie.";
    case "envoi-impossible": return "Le code n'a pas pu être envoyé. Vérifie le numéro, ou essaie l'appel vocal.";
    default: return "Ça n'a pas fonctionné. Réessaie dans un moment.";
  }
}
function messageErreurReclamation(code) {
  switch (code) {
    case "non-configure": return "La réclamation automatique n'est pas encore activée. Réessaie plus tard.";
    case "brevo-non-configure": return "L'envoi du code par courriel n'est pas encore activé. Choisis le texto si la fiche le permet, ou demande la validation manuelle : notre équipe traitera ta demande.";
    case "texto-non-configure": return "L'envoi du code par texto n'est pas encore activé. Choisis le courriel si la fiche le permet, ou demande la validation manuelle : notre équipe traitera ta demande.";
    case "destination-invalide": return "Cette coordonnée de la fiche ne permet pas de recevoir un code. Essaie l'autre moyen proposé, ou demande la validation manuelle.";
    case "reseau": return "Pas de connexion Internet. Réessaie quand le réseau revient.";
    case "jeton-invalide": return "Ta session a expiré. Reconnecte-toi, puis réessaie.";
    case "code-invalide": return "Ce code n'est pas le bon. Vérifie le code reçu et réessaie.";
    case "code-expire": return "Ce code a expiré. Relance la vérification pour en recevoir un nouveau.";
    case "trop-essais": return "Trop d'essais pour le moment. Attends quelques minutes, puis relance la vérification.";
    case "trop-tot": return "Un code vient tout juste d'être envoyé pour cette fiche. Attends une minute avant d'en redemander un.";
    case "trop-envois": return "Trop d'envois de codes pour aujourd'hui. Réessaie demain, ou demande la validation manuelle : notre équipe traitera ta demande.";
    case "fiche-introuvable": return "Cette fiche n'est plus dans le répertoire. Si elle devrait y être, demande la validation manuelle.";
    case "envoi-impossible": return "Le code n'a pas pu être envoyé. Réessaie dans un moment.";
    default: return "Ça n'a pas fonctionné. Réessaie dans un moment.";
  }
}
async function appelWorker(chemin, corps) {
  if (!utilisateur) { const e = new Error("jeton-invalide"); e.code = "jeton-invalide"; throw e; }
  let jeton = "";
  try { jeton = await utilisateur.getIdToken(); } catch (e) { /* ci-dessous */ }
  if (!jeton) { const e = new Error("jeton-invalide"); e.code = "jeton-invalide"; throw e; }
  const controleur = new AbortController();
  const minuteur = setTimeout(() => controleur.abort(), 15000);
  let reponse;
  try {
    reponse = await fetch(URL_WORKER + chemin, {
      method: "POST",
      headers: { "Content-Type": "application/json",
        "Authorization": "Bearer " + jeton },
      body: JSON.stringify(corps),
      signal: controleur.signal,
    });
  } catch (e) {
    const err = new Error("reseau"); err.code = "reseau"; throw err;
  } finally { clearTimeout(minuteur); }
  const data = await reponse.json().catch(() => null);
  if (!data || data.ok !== true) {
    const err = new Error((data && data.code) || "inconnu");
    err.code = (data && data.code) || "inconnu";
    throw err;
  }
  return data;
}
async function signalerModeration(genre) {
  try {
    await addDoc(collection(db, "signauxModeration"),
      { genre, cree: serverTimestamp() });
  } catch (e) { /* l'envoi principal a déjà réussi */ }
}

// Fiches du répertoire, relues du classeur public comme l'application.
function chargerFiches() {
  if (fichesPromise) return fichesPromise;
  fichesPromise = (async () => {
    const url = "https://docs.google.com/spreadsheets/d/" + SHEET_ID
      + "/gviz/tq?tqx=out:json&headers=1&sheet=REPERTOIRE";
    const res = await fetch(url);
    if (!res.ok) throw new Error("sheet");
    const texte = await res.text();
    const jsonStr = texte.replace(/^\\/\\*O_o\\*\\/\\s*/, "")
      .replace(/^google\\.visualization\\.Query\\.setResponse\\(/, "")
      .replace(/\\);?\\s*$/, "");
    const data = JSON.parse(jsonStr);
    if (data.status !== "ok") throw new Error("sheet");
    const rows = data.table.rows || [];
    const val = (c) => {
      if (!c || c.v === null || c.v === undefined) return "";
      if (typeof c.v === "string" && c.v.startsWith("Date(") && c.f) return String(c.f).trim();
      return String(c.v).trim();
    };
    const colLabels = (data.table.cols || []).map((c) => String(c.label || "").trim());
    let headers, dataRows;
    if (colLabels.some((h) => h !== "")) { headers = colLabels; dataRows = rows; }
    else { headers = (rows[0].c || []).map(val); dataRows = rows.slice(1); }
    const fiches = dataRows.map((r) => {
      const obj = {};
      headers.forEach((h, col) => { obj[h || ("col" + col)] = val((r.c || [])[col]); });
      return obj;
    });
    const vus = new Map();
    fiches.forEach((f) => {
      const base = businessId(f) || "item";
      const n = (vus.get(base) || 0) + 1;
      vus.set(base, n);
      f._id = n === 1 ? base : base + "-" + n;
    });
    return fiches;
  })();
  fichesPromise.catch(() => { fichesPromise = null; });
  return fichesPromise;
}

// ---------- compte (phase 1) ----------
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
async function assurerProfil(user, prenomSuggere) {
  const ref = doc(db, "users", user.uid);
  const snap = await getDoc(ref);
  if (snap.exists()) {
    const donnees = snap.data();
    // Courriel obligatoire (2026-12-26) : le courriel de connexion
    // n'était jamais copié dans le profil — la modération ne le
    // voyait pas. Rattrapage au mieux : les règles Firestore
    // actuelles refusent encore le champ « courriel » au client,
    // l'échec est silencieux et sans effet sur la connexion.
    if (!donnees.courriel && courrielValide(user.email)) {
      try {
        await setDoc(ref, { courriel: user.email.trim() }, { merge: true });
        donnees.courriel = user.email.trim();
      } catch (e) { /* règle serveur pas encore déployée */ }
    }
    return donnees;
  }
  const maintenant = new Date();
  const donnees = {
    prenom: String(prenomSuggere || "").trim().slice(0, 200),
    role: "particulier",
    cree: maintenant.toISOString(),
    pionnier: maintenant.toISOString().slice(0, 10) < "2027-12-01",
  };
  await setDoc(ref, donnees, { merge: true });
  // Signal « nouveau compte » (2026-12-27, demande de Frédéric) :
  // aucun renseignement personnel, juste le genre et l'heure, pour
  // que l'équipe soit avertie et vérifie chaque nouveau compte.
  signalerModeration("compte");
  return donnees;
}
function estEntreprise() { return !!(profil && profil.role === "entreprise"); }
function entrepriseEnAttente() {
  return estEntreprise() && profil.entrepriseStatut !== "validee";
}
function entrepriseValidee() {
  return estEntreprise() && profil.entrepriseStatut === "validee"
    && !!(profil && profil.telVerifieLe);
}
// Confirmation du courriel (2026-12-27, demande de Frédéric) :
// les comptes courriel/mot de passe créés à partir d'aujourd'hui
// doivent cliquer le lien reçu. Google/Apple confirment déjà.
// Les comptes d'avant le 2026-12-27 ne sont pas bloqués après coup.
function courrielAConfirmer() {
  if (!utilisateur || utilisateur.emailVerified) return false;
  const fournisseurs = (utilisateur.providerData || []).map((f) => f.providerId);
  if (!fournisseurs.includes("password")) return false;
  const cree = String((profil && profil.cree) || "");
  return cree >= "2026-12-27";
}
function afficherSelonProfil() {
  const connecte = !!utilisateur;
  const aConfirmer = courrielAConfirmer();
  $("zone-confirmation-courriel").hidden = !aConfirmer;
  $("zone-verif-tel").hidden = !connecte;
  $("zone-passer-entreprise").hidden = !(connecte && !estEntreprise() && !aConfirmer);
  if (connecte && !$("passer-entreprise-courriel").value) {
    $("passer-entreprise-courriel").value =
      (profil && profil.courriel) || utilisateur.email || "";
  }
  $("zone-espace-entreprise").hidden = !(connecte && estEntreprise());
  $("zone-proposer").hidden = !(connecte && !aConfirmer);
  $("zone-mes-propositions").hidden = !connecte;
  $("zone-mes-annonces-transport").hidden = !connecte;
  $("zone-inscrire-entreprise").hidden = !(connecte && entrepriseValidee());
  if (!connecte) {
    $("zone-modifier").hidden = true;
    $("zone-formulaire-proposition").hidden = true;
    return;
  }
  const verifie = !!(profil && profil.telVerifieLe);
  $("verif-tel-verifie").hidden = !verifie;
  $("verif-tel-saisie").hidden = verifie;
  $("verif-tel-code").hidden = true;
  if (verifie) {
    $("verif-tel-confirme").textContent = "Ton numéro est confirmé"
      + (profil.tel ? " : " + masquerNumero(profil.tel) : "") + ".";
  }
  // Fiche cible gardée dès le départ (2026-12-28) : visible
  // pendant l'attente, bouton un clic dès la validation.
  const cibleId = profil && profil.ficheCibleId;
  $("zone-fiche-cible").hidden = !(connecte && estEntreprise() && cibleId);
  if (cibleId) {
    $("fiche-cible-texte").textContent = entrepriseValidee()
      ? "Ta fiche « " + (profil.ficheCibleNom || "ton entreprise")
        + " » est déjà choisie : réclame-la en un clic, sans nouvelle recherche."
      : "Ta fiche « " + (profil.ficheCibleNom || "ton entreprise")
        + " » est gardée. Dès la validation, tu pourras la réclamer en un clic, sans nouvelle recherche.";
    $("reclamer-fiche-cible").hidden = !entrepriseValidee();
  }
  if (estEntreprise()) {
    if (entrepriseEnAttente()) {
      $("espace-entreprise-statut").textContent =
        "⏳ Privilèges entreprise en suspend : notre équipe valide présentement ton numéro. Ton compte reste utilisable comme membre ordinaire ; cet espace s'activera dès la validation."
        + (verifie ? "" : " Première étape : vérifie ton numéro — c'est la carte « Vérifier mon numéro » ci-dessus.");
      $("zone-reclamer").hidden = true;
      $("zone-mes-fiches").hidden = true;
    } else {
      $("espace-entreprise-statut").textContent = verifie
        ? "Numéro vérifié ✓ — ton compte entreprise est validé."
        : "Numéro pas encore vérifié — vérifie-le ci-dessus pour obtenir le crochet vert.";
      $("zone-reclamer").hidden = false;
      $("zone-mes-fiches").hidden = !entrepriseValidee();
    }
  }
}
let prenomEnAttente = "";
onAuthStateChanged(auth, async (user) => {
  utilisateur = user;
  $("compte-chargement").hidden = true;
  if (!user) {
    profil = null;
    $("compte-connecte").hidden = true;
    $("compte-deconnecte").hidden = false;
    afficherSelonProfil();
    return;
  }
  $("compte-deconnecte").hidden = true;
  $("compte-connecte").hidden = false;
  $("compte-courriel").textContent = user.email || "";
  try {
    const suggere = prenomEnAttente
      || (user.displayName ? user.displayName.split(" ")[0] : "");
    profil = await assurerProfil(user, suggere);
  } catch (e) { profil = profil || { role: "particulier" }; }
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
  afficherSelonProfil();
  if (entrepriseValidee()) chargerMesFiches();
  chargerMesPropositions();
  chargerMesAnnoncesTransport();
  traiterFicheDemandee();
  traiterProposerDemande();
});
// Fiche cible (2026-12-28) : gardée côté serveur par le Worker
// dès le premier clic « Réclamer », même avant le passage en
// entreprise ou pendant l'attente de validation.
async function enregistrerFicheCible(fiche) {
  try {
    const rep = await appelWorker("/fiche-cible", { ficheId: fiche._id });
    profil = { ...(profil || {}), ficheCibleId: rep.ficheId || fiche._id,
      ficheCibleNom: rep.nomFiche || displayName(fiche) };
    afficherSelonProfil();
  } catch (e) { /* le lien ?fiche= reste un filet */ }
}
async function ouvrirFicheCible() {
  const ficheId = profil && profil.ficheCibleId;
  if (!ficheId) return;
  try {
    const fiches = await chargerFiches();
    const fiche = fiches.find((f) => f._id === ficheId) || null;
    if (!fiche) {
      montrer("compte-demande-fiche",
        "Cette fiche n'est plus dans le répertoire. Cherche ton entreprise ci-dessous.");
      return;
    }
    choisirFiche(fiche);
    $("zone-espace-entreprise").scrollIntoView({ behavior: "smooth" });
  } catch (e) { /* recherche manuelle ci-dessous reste offerte */ }
}
$("reclamer-fiche-cible").addEventListener("click", ouvrirFicheCible);
async function traiterFicheDemandee() {
  if (!utilisateur) return;
  const ficheId = new URLSearchParams(location.search).get("fiche")
    || (profil && profil.ficheCibleId) || "";
  if (!ficheId) return;
  let fiche = null;
  try {
    const fiches = await chargerFiches();
    fiche = fiches.find((f) => f._id === ficheId) || null;
  } catch (e) { /* message générique ci-dessous */ }
  const nom = fiche ? displayName(fiche) : "cette entreprise";
  if (!fiche) {
    montrer("compte-demande-fiche",
      "Cette fiche n'est plus dans le répertoire. Cherche ton entreprise ci-dessous.");
    return;
  }
  // Garder la fiche dès le départ, quel que soit l'état du compte.
  if (!profil || profil.ficheCibleId !== fiche._id) {
    await enregistrerFicheCible(fiche);
  }
  if (!estEntreprise()) {
    montrer("compte-demande-fiche",
      "Vous êtes le propriétaire de " + nom + " ? Ta fiche est gardée. Pour la réclamer, il faut un compte entreprise : vérifie ton numéro, puis passe en compte entreprise ci-dessous. Après validation, un seul clic suffira.");
    return;
  }
  if (entrepriseEnAttente()) {
    montrer("compte-demande-fiche",
      "⏳ Validation en cours : ta fiche de " + nom + " est gardée. Tu pourras la réclamer en un clic dès la validation, sans nouvelle recherche.");
    return;
  }
  montrer("compte-demande-fiche", "");
  choisirFiche(fiche);
  $("zone-espace-entreprise").scrollIntoView({ behavior: "smooth" });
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
  try { await sendPasswordResetEmail(auth, courriel); } catch (e) { /* réponse identique */ }
  montrer("connexion-succes",
    "Si un compte existe avec ce courriel, un lien pour changer le mot de passe vient d'être envoyé.");
});
$("form-inscription").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  montrer("inscription-erreur", "");
  occuper("inscription-bouton", true, "Un instant…");
  prenomEnAttente = $("inscription-prenom").value.trim();
  try {
    const cred = await createUserWithEmailAndPassword(auth,
      $("inscription-courriel").value.trim(), $("inscription-mdp").value);
    $("inscription-mdp").value = "";
    try { await sendEmailVerification(cred.user); } catch (e) { /* renvoi possible dans Mon compte */ }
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
$("confirmation-courriel-renvoyer").addEventListener("click", async () => {
  montrer("confirmation-courriel-erreur", ""); montrer("confirmation-courriel-succes", "");
  if (!utilisateur) return;
  try {
    await sendEmailVerification(utilisateur);
    montrer("confirmation-courriel-succes", "✓ Courriel de confirmation renvoyé. Clique le lien reçu.");
  } catch (e) {
    montrer("confirmation-courriel-erreur", messageErreur(e));
  }
});
$("confirmation-courriel-verifier").addEventListener("click", async () => {
  montrer("confirmation-courriel-erreur", ""); montrer("confirmation-courriel-succes", "");
  if (!utilisateur) return;
  try {
    await utilisateur.reload();
    if (utilisateur.emailVerified) {
      afficherSelonProfil();
    } else {
      montrer("confirmation-courriel-erreur",
        "Pas encore confirmé. Clique le lien dans le courriel reçu, puis réessaie.");
    }
  } catch (e) {
    montrer("confirmation-courriel-erreur", messageErreur(e));
  }
});
$("compte-deconnexion").addEventListener("click", async () => {
  montrer("compte-erreur-connecte", "");
  try { await signOut(auth); }
  catch (e) { montrer("compte-erreur-connecte", "La déconnexion n'a pas fonctionné. Réessaie."); }
});

// ---------- vérification du numéro ----------
async function demarrerVerification(canal) {
  montrer("verif-tel-erreur", ""); montrer("verif-tel-succes", "");
  const norm = normaliserNumero($("verif-tel-numero").value);
  if (!norm.ok) { montrer("verif-tel-erreur", norm.erreur); return; }
  numeroEnVerification = norm.e164;
  canalVerification = canal === "appel" ? "appel" : "sms";
  occuper("verif-tel-texto", true, "Un instant…");
  try {
    await appelWorker("/demarrer",
      { numero: numeroEnVerification, canal: canalVerification });
    $("verif-tel-saisie").hidden = true;
    $("verif-tel-code").hidden = false;
    $("verif-tel-code-texte").textContent = canalVerification === "appel"
      ? "Un appel vocal va te donner un code pour le " + masquerNumero(numeroEnVerification) + ". Écris-le ici :"
      : "Un code a été envoyé par texto au " + masquerNumero(numeroEnVerification) + ". Écris-le ici :";
    montrer("verif-tel-succes", "✓ Code envoyé.");
  } catch (e) {
    montrer("verif-tel-erreur", messageErreurVerification(e && e.code));
  } finally {
    occuper("verif-tel-texto", false, "Recevoir mon code par texto");
  }
}
$("verif-tel-texto").addEventListener("click", () => demarrerVerification("sms"));
$("verif-tel-appel").addEventListener("click", () => demarrerVerification("appel"));
$("verif-tel-renvoyer").addEventListener("click", async () => {
  montrer("verif-tel-erreur", ""); montrer("verif-tel-succes", "");
  try {
    await appelWorker("/demarrer",
      { numero: numeroEnVerification, canal: canalVerification });
    montrer("verif-tel-succes", "✓ Nouveau code envoyé.");
  } catch (e) {
    montrer("verif-tel-erreur", messageErreurVerification(e && e.code));
  }
});
$("verif-tel-modifier").addEventListener("click", () => {
  $("verif-tel-code").hidden = true;
  $("verif-tel-saisie").hidden = false;
  montrer("verif-tel-erreur", ""); montrer("verif-tel-succes", "");
});
$("verif-tel-changer").addEventListener("click", () => {
  $("verif-tel-verifie").hidden = true;
  $("verif-tel-saisie").hidden = false;
  montrer("verif-tel-erreur", ""); montrer("verif-tel-succes", "");
});
$("verif-tel-confirmer").addEventListener("click", async () => {
  montrer("verif-tel-erreur", ""); montrer("verif-tel-succes", "");
  const code = $("verif-tel-code-saisie").value.trim();
  if (!/^\\d{4,10}$/.test(code)) {
    montrer("verif-tel-erreur", "Le code reçu compte de 4 à 10 chiffres.");
    return;
  }
  occuper("verif-tel-confirmer", true, "Un instant…");
  try {
    const rep = await appelWorker("/confirmer",
      { numero: numeroEnVerification, code });
    profil = { ...(profil || {}), tel: rep.tel || numeroEnVerification,
      telVerifieLe: rep.telVerifieLe || new Date().toISOString() };
    $("verif-tel-code-saisie").value = "";
    afficherSelonProfil();
    montrer("verif-tel-succes", "✓ Ton numéro est confirmé.");
  } catch (e) {
    montrer("verif-tel-erreur", messageErreurVerification(e && e.code));
  } finally {
    occuper("verif-tel-confirmer", false, "Confirmer le code");
  }
});

// ---------- passer en entreprise ----------
$("passer-entreprise-bouton").addEventListener("click", async () => {
  montrer("passer-entreprise-erreur", "");
  if (!(profil && profil.telVerifieLe)) {
    montrer("passer-entreprise-erreur",
      "Vérifie d'abord ton numéro de téléphone ci-dessus : un compte entreprise exige un numéro vérifié.");
    $("zone-verif-tel").scrollIntoView({ behavior: "smooth" });
    return;
  }
  const courrielEntreprise = $("passer-entreprise-courriel").value.trim();
  if (!courrielValide(courrielEntreprise)) {
    montrer("passer-entreprise-erreur",
      "Écris un courriel valide : un compte entreprise exige un courriel, pour t'avertir quand il est validé.");
    $("passer-entreprise-courriel").focus();
    return;
  }
  const ok = window.confirm(
    "Passer ton compte en entreprise ? Notre équipe validera ton numéro avant l'activation des privilèges entreprise.");
  if (!ok) return;
  occuper("passer-entreprise-bouton", true, "Un instant…");
  try {
    await setDoc(doc(db, "users", utilisateur.uid),
      { role: "entreprise", entrepriseStatut: "en-attente" }, { merge: true });
    profil = { ...(profil || {}), role: "entreprise",
      entrepriseStatut: "en-attente", courriel: courrielEntreprise };
    // Enregistrement du courriel au profil, au mieux : refusé par
    // les règles Firestore actuelles (champ pas encore permis),
    // il passera dès leur déploiement, sans changer ce code.
    try {
      await setDoc(doc(db, "users", utilisateur.uid),
        { courriel: courrielEntreprise }, { merge: true });
    } catch (e) { /* règle serveur pas encore déployée */ }
    await signalerModeration("entreprise");
    // Demande datée côté serveur (2026-12-28) : c'est elle qui
    // déclenchera le courriel de validation automatique avec le
    // lien direct vers la fiche gardée. Au mieux, sans bloquer.
    try {
      await appelWorker("/entreprise/demande",
        { ficheId: (profil && profil.ficheCibleId) || "" });
    } catch (e) { /* le signal de modération est déjà parti */ }
    $("compte-role").textContent = "Entreprise";
    $("compte-statut-titre").hidden = false;
    $("compte-statut").hidden = false;
    $("compte-statut").textContent = "En attente de validation";
    afficherSelonProfil();
    $("zone-espace-entreprise").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    montrer("passer-entreprise-erreur",
      "Le changement n'a pas pu être enregistré. Réessaie dans un moment.");
  } finally {
    occuper("passer-entreprise-bouton", false, "Passer mon compte en entreprise");
  }
});

// ---------- réclamation ----------
// Même règle que le répertoire : seul le terme final est compté, une
// fois, à la sortie du champ, au clic sur un résultat ou au départ.
let termeFicheEnAttente = "";
let nbFicheEnAttente = 0;
let dernierTermeFiche = "";
function mesurerRechercheFiche() {
  const t = termeFicheEnAttente.trim();
  if (t.length < 3 || t.toLowerCase() === dernierTermeFiche) return;
  dernierTermeFiche = t.toLowerCase();
  if (window.fpMesurerRecherche)
    window.fpMesurerRecherche(t, nbFicheEnAttente, "compte-reclamer");
}
$("recherche-fiche").addEventListener("blur", mesurerRechercheFiche);
window.addEventListener("pagehide", mesurerRechercheFiche);
$("recherche-fiche").addEventListener("input", async () => {
  const q = sansAccents($("recherche-fiche").value.trim());
  const liste = $("resultats-fiche");
  montrer("recherche-fiche-erreur", "");
  if (q.length < 2) { termeFicheEnAttente = ""; liste.innerHTML = ""; return; }
  let fiches;
  try { fiches = await chargerFiches(); }
  catch (e) {
    montrer("recherche-fiche-erreur",
      "Impossible de charger le répertoire pour le moment. Vérifie ta connexion, puis réessaie.");
    return;
  }
  const resultats = fiches
    .filter((f) => (f["Name"] || "").trim())
    .filter((f) => sansAccents(displayName(f) + " " + (f["Ville"] || "")
      + " " + (f["Catégorie"] || "")).includes(q))
    .slice(0, 20);
  termeFicheEnAttente = $("recherche-fiche").value.trim();
  nbFicheEnAttente = resultats.length;
  liste.innerHTML = resultats.map((f) => {
    const mienne = mesReclamations.some(
      (r) => r.ficheId === f._id && r.statut === "accordee");
    return "<li><span class=\\"nom\\">" + echapper(displayName(f)) + "</span>"
      + "<div class=\\"meta\\">" + echapper(f["Catégorie"] || "")
      + (f["Ville"] ? " — " + echapper(f["Ville"]) : "") + "</div>"
      + "<button type=\\"button\\" data-fiche=\\"" + echapper(f._id) + "\\">"
      + (mienne ? "Modifier ma fiche" : "Réclamer cette fiche") + "</button></li>";
  }).join("") || "<li>Aucune fiche trouvée avec ce nom.</li>";
  liste.querySelectorAll("button[data-fiche]").forEach((b) => {
    b.addEventListener("click", () => {
      mesurerRechercheFiche();
      const fiche = fiches.find((f) => f._id === b.dataset.fiche);
      if (!fiche) return;
      const mienne = mesReclamations.some(
        (r) => r.ficheId === fiche._id && r.statut === "accordee");
      if (mienne) ouvrirModification(fiche);
      else choisirFiche(fiche);
    });
  });
});
async function choisirFiche(fiche) {
  ficheChoisie = fiche;
  canalActif = null;
  const panneau = $("panneau-reclamation");
  panneau.hidden = false;
  montrer("reclamation-erreur", ""); montrer("reclamation-succes", "");
  $("reclamation-code-zone").hidden = true;
  $("reclamation-titre").textContent = "⚡ Réclamation automatique";
  const nom = displayName(fiche);
  const mienne = mesReclamations.some(
    (r) => r.ficheId === fiche._id && r.statut === "accordee");
  if (mienne) {
    $("reclamation-texte").textContent =
      "✅ Cette fiche est déjà rattachée à ton compte : tu peux la modifier dans « Mes fiches » ci-dessous.";
    $("reclamation-texto").hidden = true;
    $("reclamation-courriel").hidden = true;
    $("reclamation-manuelle-bouton").hidden = true;
    $("reclamation-manuelle-lien").hidden = true;
    return;
  }
  let dejaReclamee = false;
  try {
    const snap = await getDoc(doc(db, "fichesReclamees", fiche._id));
    dejaReclamee = snap.exists();
  } catch (e) { /* le Worker reste le juge */ }
  // Étape 3 : tentative sans code seulement pour la fiche
  // gardée d'un compte validé; le Worker revérifie tout et
  // répond « code-requis » en cas d'écart.
  if (entrepriseValidee() && profil && profil.ficheCibleId === fiche._id) {
    $("reclamation-texte").textContent =
      "Ton compte est validé et ta fiche est déjà choisie : on vérifie la correspondance de tes coordonnées, sans code supplémentaire si elles correspondent." ;
    $("reclamation-texto").hidden = true;
    $("reclamation-courriel").hidden = true;
    $("reclamation-manuelle-bouton").hidden = true;
    $("reclamation-manuelle-lien").hidden = true;
    panneau.scrollIntoView({ behavior: "smooth" });
    const repAuto = await demarrerReclamation("auto");
    if (!repAuto || repAuto.voie !== "code-requis") return;
  }
  const canaux = canauxDisponibles(fiche["Téléphone"] || "", fiche["Courriel"] || "");
  if (dejaReclamee) {
    $("reclamation-texte").textContent =
      "La fiche de " + nom + " est déjà réclamée par un compte entreprise. Si c'est bien ton entreprise, demande la validation manuelle : notre équipe vérifiera.";
    $("reclamation-texto").hidden = true;
    $("reclamation-courriel").hidden = true;
    $("reclamation-manuelle-bouton").hidden = false;
    $("reclamation-manuelle-lien").hidden = true;
    return;
  }
  if (canaux.length > 0) {
    $("reclamation-texte").textContent =
      "Vous êtes le propriétaire de " + nom + " ? Tes coordonnées ne correspondent pas encore à la fiche, ou la fiche n'était pas gardée : un code de confirmation aux coordonnées de la fiche est donc requis. Choisis le moyen :";
    $("reclamation-texto").hidden = !canaux.includes("texto");
    if (canaux.includes("texto")) {
      $("reclamation-texto").textContent =
        "Recevoir un code par texto au " + masquerTelephone(fiche["Téléphone"]);
    }
    $("reclamation-courriel").hidden = !canaux.includes("courriel");
    if (canaux.includes("courriel")) {
      $("reclamation-courriel").textContent =
        "Recevoir un code par courriel à " + masquerCourriel(fiche["Courriel"]);
    }
    $("reclamation-manuelle-bouton").hidden = true;
    $("reclamation-manuelle-lien").hidden = false;
  } else {
    $("reclamation-texte").textContent =
      "La fiche de " + nom + " n'a ni numéro de téléphone ni courriel utilisables pour recevoir un code : ta demande partira en validation manuelle par notre équipe.";
    $("reclamation-texto").hidden = true;
    $("reclamation-courriel").hidden = true;
    $("reclamation-manuelle-bouton").hidden = false;
    $("reclamation-manuelle-lien").hidden = true;
  }
  panneau.scrollIntoView({ behavior: "smooth" });
}
async function demarrerReclamation(canal) {
  if (!ficheChoisie) return;
  montrer("reclamation-erreur", ""); montrer("reclamation-succes", "");
  const boutons = ["reclamation-texto", "reclamation-courriel",
    "reclamation-manuelle-bouton"];
  boutons.forEach((id) => { $(id).disabled = true; });
  try {
    const rep = await appelWorker("/reclamation/demarrer", {
      ficheId: ficheChoisie._id,
      nomFiche: displayName(ficheChoisie),
      telephoneFiche: ficheChoisie["Téléphone"] || "",
      courrielFiche: ficheChoisie["Courriel"] || "",
      canal,
    });
    if (rep.voie === "code-requis") {
      return rep;
    } else if (rep.statut === "accordee") {
      reclamationAccordee();
    } else if (rep.voie === "texto" || rep.voie === "courriel") {
      canalActif = rep.voie;
      $("reclamation-texte").textContent = canalActif === "texto"
        ? "Un code à 6 chiffres a été envoyé par texto au "
          + masquerTelephone(ficheChoisie["Téléphone"]) + ". Écris-le ici :"
        : "Un code à 6 chiffres a été envoyé par courriel à "
          + masquerCourriel(ficheChoisie["Courriel"]) + ". Écris-le ici :";
      $("reclamation-texto").hidden = true;
      $("reclamation-courriel").hidden = true;
      $("reclamation-manuelle-bouton").hidden = true;
      $("reclamation-manuelle-lien").hidden = true;
      $("reclamation-code-zone").hidden = false;
      $("reclamation-code").value = "";
    } else {
      $("reclamation-titre").textContent = "📥 Demande envoyée";
      $("reclamation-texte").textContent =
        "Ta demande est envoyée à notre équipe, qui la validera manuellement. Tu seras avisé dès que la fiche sera rattachée à ton compte.";
      $("reclamation-texto").hidden = true;
      $("reclamation-courriel").hidden = true;
      $("reclamation-manuelle-bouton").hidden = true;
      $("reclamation-manuelle-lien").hidden = true;
      if (entrepriseValidee()) chargerMesFiches();
    }
  } catch (e) {
    montrer("reclamation-erreur", messageErreurReclamation(e && e.code));
    return rep;
  } finally {
    boutons.forEach((id) => { $(id).disabled = false; });
  }
}
function reclamationAccordee() {
  $("zone-fiche-cible").hidden = true;
  $("reclamation-titre").textContent = "✅ Fiche réclamée";
  $("reclamation-texte").textContent =
    "Ta propriété de la fiche est confirmée : elle est maintenant rattachée à ton compte entreprise. Tu peux la modifier dans « Mes fiches » ci-dessous.";
  $("reclamation-texto").hidden = true;
  $("reclamation-courriel").hidden = true;
  $("reclamation-manuelle-bouton").hidden = true;
  $("reclamation-manuelle-lien").hidden = true;
  $("reclamation-code-zone").hidden = true;
  if (entrepriseValidee()) chargerMesFiches();
}
$("reclamation-texto").addEventListener("click", () => demarrerReclamation("texto"));
$("reclamation-courriel").addEventListener("click", () => demarrerReclamation("courriel"));
$("reclamation-manuelle-bouton").addEventListener("click", () => demarrerReclamation("manuelle"));
$("reclamation-manuelle-lien").addEventListener("click", () => demarrerReclamation("manuelle"));
$("reclamation-renvoyer").addEventListener("click", async () => {
  if (!canalActif) return;
  montrer("reclamation-erreur", ""); montrer("reclamation-succes", "");
  occuper("reclamation-renvoyer", true, "Un instant…");
  try {
    const rep = await appelWorker("/reclamation/demarrer", {
      ficheId: ficheChoisie._id,
      nomFiche: displayName(ficheChoisie),
      telephoneFiche: ficheChoisie["Téléphone"] || "",
      courrielFiche: ficheChoisie["Courriel"] || "",
      canal: canalActif,
    });
    if (rep.statut === "accordee") { reclamationAccordee(); return; }
    $("reclamation-code").value = "";
    montrer("reclamation-succes", "✓ Nouveau code envoyé.");
  } catch (e) {
    montrer("reclamation-erreur", messageErreurReclamation(e && e.code));
  } finally {
    occuper("reclamation-renvoyer", false, "Renvoyer le code");
  }
});
$("reclamation-confirmer").addEventListener("click", async () => {
  montrer("reclamation-erreur", ""); montrer("reclamation-succes", "");
  const code = $("reclamation-code").value.trim();
  if (!/^\\d{6}$/.test(code)) {
    montrer("reclamation-erreur", "Le code reçu compte 6 chiffres.");
    return;
  }
  occuper("reclamation-confirmer", true, "Un instant…");
  try {
    await appelWorker("/reclamation/confirmer",
      { ficheId: ficheChoisie._id, code });
    reclamationAccordee();
  } catch (e) {
    montrer("reclamation-erreur", messageErreurReclamation(e && e.code));
  } finally {
    occuper("reclamation-confirmer", false, "Confirmer le code");
  }
});

// ---------- Mes fiches ----------
async function chargerMesFiches() {
  if (!utilisateur) return;
  const zone = $("mes-fiches-liste");
  try {
    const [snapRec, snapMod, fiches] = await Promise.all([
      getDocs(query(collection(db, "reclamations"),
        where("uid", "==", utilisateur.uid))),
      getDocs(query(collection(db, "modifications"),
        where("uid", "==", utilisateur.uid))),
      chargerFiches().catch(() => []),
    ]);
    mesReclamations = snapRec.docs.map((d) => ({ id: d.id, ...d.data() }));
    const modifications = snapMod.docs.map((d) => ({ id: d.id, ...d.data() }));
    const accordees = mesReclamations.filter((r) => r.statut === "accordee");
    const enValidation = mesReclamations.filter((r) => r.statut === "manuelle");
    let html = "";
    if (accordees.length === 0 && enValidation.length === 0) {
      html += "<p class=\\"compte-note\\">Aucune fiche réclamée pour le moment. Réclame la fiche de ton commerce ci-dessus : elle apparaîtra ici, prête à modifier.</p>";
    }
    html += "<ul class=\\"compte-resultats\\">";
    accordees.forEach((r) => {
      const fiche = fiches.find((f) => f._id === r.ficheId);
      html += "<li><span class=\\"nom\\">"
        + echapper(fiche ? displayName(fiche) : (r.nomFiche || "Ma fiche"))
        + "</span>"
        + (fiche
          ? "<br><button type=\\"button\\" data-modifier=\\"" + echapper(r.ficheId)
            + "\\">Modifier ma fiche</button>"
          : "<div class=\\"meta\\">Fiche introuvable dans le répertoire actuel — réessaie plus tard.</div>")
        + "</li>";
    });
    enValidation.forEach((r) => {
      html += "<li><span class=\\"nom\\">" + echapper(r.nomFiche || "Ma fiche")
        + "</span><div class=\\"meta\\">⏳ Réclamation en validation manuelle par notre équipe</div></li>";
    });
    html += "</ul>";
    zone.innerHTML = html;
    zone.querySelectorAll("button[data-modifier]").forEach((b) => {
      b.addEventListener("click", () => {
        const fiche = fiches.find((f) => f._id === b.dataset.modifier);
        if (fiche) ouvrirModification(fiche);
      });
    });
    const enAttente = modifications.filter((m) => m.statut === "en-attente");
    $("mes-modifications").innerHTML = enAttente.length === 0 ? ""
      : "<h3>Modifications en attente d'approbation</h3>"
        + "<ul class=\\"compte-resultats\\">"
        + enAttente.map((m) => "<li><span class=\\"nom\\">"
          + echapper(m.nomFiche || "Ma fiche") + "</span>"
          + "<div class=\\"meta\\">"
          + echapper(Object.keys(m.changements || {})
              .map((cle) => LIBELLES_CHAMPS[cle] || cle).join(" · "))
          + " — ⏳ en attente d'approbation</div></li>").join("")
        + "</ul>";
  } catch (e) {
    zone.innerHTML = "<p class=\\"compte-note\\">Impossible de charger tes fiches pour le moment. Vérifie ta connexion — rien n'est perdu.</p>";
  }
}

// ---------- Modifier ma fiche ----------
function maxPhotos() { return (profil && profil.pionnier) ? 5 : 1; }
function ouvrirModification(fiche) {
  ficheEnModification = fiche;
  const actuelles = valeursActuellesFiche(fiche);
  $("modifier-titre").textContent = "Modifier ma fiche — " + displayName(fiche);
  $("modif-adresse").value = actuelles.adresse;
  $("modif-telephone").value = actuelles.telephone;
  $("modif-courriel").value = actuelles.courriel;
  $("modif-site").value = actuelles.site;
  $("modif-heures").value = actuelles.heures;
  $("modif-lien-google").value = actuelles.lienGoogle;
  $("modif-description").value = actuelles.description;
  photosModif = (actuelles.photos || []).slice();
  photosNouvelles = new Set();
  montrer("modifier-erreur", ""); montrer("modifier-succes", "");
  montrer("modifier-photo-erreur", "");
  afficherPhotosModif();
  $("zone-modifier").hidden = false;
  $("zone-modifier").scrollIntoView({ behavior: "smooth" });
}
function afficherPhotosModif() {
  const max = maxPhotos();
  $("modifier-photos-note").textContent = max > 1
    ? "Entreprise pionnière : jusqu'à 5 photos sur ta fiche (" + photosModif.length + "/5). La première est la photo principale (ton logo ou ta photo)."
    : "Une photo sur ta fiche : ton logo ou ta photo principale. Les entreprises pionnières peuvent en mettre jusqu'à 5.";
  $("modifier-photos").innerHTML = photosModif.length === 0
    ? "<p class=\\"compte-note\\">Aucune photo pour le moment.</p>"
    : photosModif.map((url, i) =>
      "<figure><img src=\\"" + echapper(url) + "\\" alt=\\"\\">"
      + "<figcaption>" + (i === 0 ? "Photo principale" : "Photo " + (i + 1))
      + "</figcaption>"
      + "<button type=\\"button\\" data-retirer-photo=\\"" + i + "\\">Retirer</button>"
      + "</figure>").join("");
  $("modifier-photos").querySelectorAll("button[data-retirer-photo]")
    .forEach((b) => {
      b.addEventListener("click", async () => {
        const i = Number(b.dataset.retirerPhoto);
        const url = photosModif[i];
        photosModif.splice(i, 1);
        afficherPhotosModif();
        // Seule une photo téléversée à l'instant, pas encore envoyée,
        // est effacée du Storage ; une photo déjà publiée reste en
        // place jusqu'à l'approbation de la modification.
        if (url && photosNouvelles.has(url)) {
          photosNouvelles.delete(url);
          try { await deleteObject(ref(storage, url)); } catch (e) { /* déjà partie */ }
        }
      });
    });
  $("modifier-photo-ajouter").hidden = !(max > 1 && photosModif.length < max);
  if (max > 1) {
    $("modifier-photo-ajouter").textContent =
      "Ajouter une photo (" + photosModif.length + "/5)";
  }
  $("modifier-photo-changer").textContent = photosModif.length === 0
    ? "Ajouter la photo" : "Changer la photo";
}
let modePhoto = "remplacer";
$("modifier-photo-changer").addEventListener("click", () => {
  modePhoto = "remplacer";
  $("modifier-photo-fichier").click();
});
$("modifier-photo-ajouter").addEventListener("click", () => {
  modePhoto = "ajouter";
  $("modifier-photo-fichier").click();
});
$("modifier-photo-fichier").addEventListener("change", async (ev) => {
  const fichier = ev.target.files && ev.target.files[0];
  ev.target.value = "";
  if (!fichier || !ficheEnModification || !utilisateur) return;
  montrer("modifier-photo-erreur", "");
  const types = ["image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic"];
  if (!types.includes(fichier.type)) {
    montrer("modifier-photo-erreur",
      "Ce fichier n'est pas une photo acceptée (JPEG, PNG, WebP ou HEIC).");
    return;
  }
  if (fichier.size >= 10 * 1024 * 1024) {
    montrer("modifier-photo-erreur", "Cette photo est trop lourde : 10 Mo maximum.");
    return;
  }
  occuper("modifier-photo-changer", true, "Téléversement…");
  occuper("modifier-photo-ajouter", true, "Téléversement…");
  try {
    const chemin = "photos-fiches/" + utilisateur.uid + "/"
      + ficheEnModification._id + "-" + Date.now() + ".jpg";
    const reference = ref(storage, chemin);
    await uploadBytes(reference, fichier,
      { contentType: fichier.type || "image/jpeg" });
    const url = await getDownloadURL(reference);
    photosNouvelles.add(url);
    if (modePhoto === "remplacer" || photosModif.length === 0) {
      photosModif[0] = url;
    } else if (photosModif.length < maxPhotos()) {
      photosModif.push(url);
    }
    afficherPhotosModif();
  } catch (e) {
    montrer("modifier-photo-erreur",
      "Le téléversement de la photo n'a pas fonctionné. Réessaie dans un moment.");
  } finally {
    occuper("modifier-photo-changer", false);
    occuper("modifier-photo-ajouter", false);
    afficherPhotosModif();
  }
});
$("modifier-annuler").addEventListener("click", () => {
  $("zone-modifier").hidden = true;
  ficheEnModification = null;
});
$("form-modifier").addEventListener("submit", (ev) => {
  ev.preventDefault();
  montrer("modifier-erreur", ""); montrer("modifier-succes", "");
  if (!ficheEnModification) return;
  const resultat = construireModification(
    valeursActuellesFiche(ficheEnModification), {
      adresse: $("modif-adresse").value,
      telephone: $("modif-telephone").value,
      courriel: $("modif-courriel").value,
      site: $("modif-site").value,
      heures: $("modif-heures").value,
      description: $("modif-description").value,
      lienGoogle: $("modif-lien-google").value,
      photos: photosModif,
    });
  if (!resultat.ok) {
    montrer("modifier-erreur", resultat.erreur);
    return;
  }
  changementsEnAttente = resultat.changements;
  $("certification").hidden = false;
});
$("certification-annuler").addEventListener("click", () => {
  $("certification").hidden = true;
  changementsEnAttente = null;
  certificationAction = null;
});
$("certification-certifier").addEventListener("click", async () => {
  if (certificationAction) {
    const action = certificationAction;
    certificationAction = null;
    $("certification").hidden = true;
    await action();
    return;
  }
  if (!changementsEnAttente || !ficheEnModification || !utilisateur) return;
  occuper("certification-certifier", true, "Un instant…");
  try {
    await addDoc(collection(db, "modifications"), {
      uid: utilisateur.uid,
      ficheId: ficheEnModification._id,
      nomFiche: displayName(ficheEnModification),
      changements: changementsEnAttente,
      statut: "en-attente",
      creeLe: serverTimestamp(),
      certifieLe: new Date().toISOString(),
    });
    await signalerModeration("modification");
    $("certification").hidden = true;
    changementsEnAttente = null;
    photosNouvelles = new Set();
    montrer("modifier-succes",
      "✅ Modifications envoyées : elles paraîtront après approbation par notre équipe.");
    if (entrepriseValidee()) chargerMesFiches();
  } catch (e) {
    $("certification").hidden = true;
    montrer("modifier-erreur",
      "L'envoi n'a pas fonctionné. Vérifie ta connexion, puis réessaie — tes changements sont toujours dans le formulaire.");
  } finally {
    occuper("certification-certifier", false, "Je certifie");
  }
});

// ---------- Proposer / Mes propositions / Transport (phase 3) ----------
// Mêmes types, champs, plafonds, statuts et signaux que l'application
// (src/lib/propositionsForm.js, limites.js, transport.js,
// usePropositions.js, useTransport.js). Rien ne paraît avant
// approbation de l'équipe ; les règles Firestore/Storage inchangées
// sont le vrai garde-fou (chacun ne touche que ses documents).
const CHAMPS_PROPOSITION = {
  entreprise: [
    { cle: "nom", etiquette: "Nom de l'entreprise", requis: true, max: 300 },
    { cle: "categorie", etiquette: "Catégorie", max: 120 },
    { cle: "ville", etiquette: "Ville", requis: true, max: 120 },
    { cle: "adresse", etiquette: "Adresse", max: 400 },
    { cle: "telephone", etiquette: "Téléphone", type: "tel", max: 40 },
    { cle: "courriel", etiquette: "Courriel", type: "email", max: 200 },
    { cle: "site", etiquette: "Site Internet", max: 500 },
    { cle: "services", etiquette: "Services en français (décrire)", multiligne: true, max: 1500 },
    { cle: "contact", etiquette: "Votre nom et votre lien avec l’entreprise", max: 200 },
  ],
  evenement: [
    { cle: "nom", etiquette: "Nom de l'événement", requis: true, max: 300 },
    { cle: "dateDebut", etiquette: "Date de début", requis: true, selecteur: "date" },
    { cle: "dateFin", etiquette: "Date de fin (si plusieurs jours)", selecteur: "date" },
    { cle: "heure", etiquette: "Heure", selecteur: "heure" },
    { cle: "lieu", etiquette: "Lieu", max: 300 },
    { cle: "ville", etiquette: "Ville", max: 120 },
    { cle: "description", etiquette: "Description", multiligne: true, max: 3000 },
    { cle: "lien", etiquette: "Lien (site ou billetterie)", max: 600 },
    { cle: "votreNom", etiquette: "Votre nom", max: 200 },
  ],
  bien: [
    { cle: "typeBien", etiquette: "À vendre ou à louer", requis: true,
      choix: ["À vendre", "À louer"], defaut: "À vendre" },
    { cle: "ville", etiquette: "Ville", requis: true, max: 120 },
    { cle: "adresse", etiquette: "Adresse", max: 400 },
    { cle: "prix", etiquette: "Prix", max: 60 },
    { cle: "chambres", etiquette: "Nombre de chambres", max: 40 },
    { cle: "description", etiquette: "Description", multiligne: true, max: 3000 },
    { cle: "telephone", etiquette: "Téléphone", type: "tel", max: 40 },
    { cle: "courriel", etiquette: "Courriel", type: "email", max: 200 },
    { cle: "messenger", etiquette: "Messenger (nom d'utilisateur ou lien m.me)", max: 500 },
    { cle: "votreNom", etiquette: "Votre nom", max: 200 },
  ],
};
const TITRES_PROPOSITION = {
  entreprise: "Proposer une entreprise",
  evenement: "Proposer un événement",
  bien: "Proposer un bien immobilier",
};
const LIBELLES_TYPE_PROPOSITION = {
  entreprise: "Entreprise", evenement: "Événement", bien: "Bien immobilier",
};
const EMOJIS_TYPE_PROPOSITION = { entreprise: "🏢", evenement: "🎟️", bien: "🏠" };
const PLAFONDS = {
  particulier: { biensTotal: null, biensParSection: 1, evenements: 1, photosParBien: 5 },
  entreprise: { biensTotal: 5, biensParSection: null, evenements: 5, photosParBien: 10 },
  particulierPionnier: { biensTotal: null, biensParSection: 2, evenements: 2, photosParBien: 8 },
  entreprisePionniere: { biensTotal: 5, biensParSection: null, evenements: 5, photosParBien: 13 },
};
function roleEffectif() { return entrepriseValidee() ? "entreprise" : "particulier"; }
function plafondsPour(role, pionnier) {
  if (role === "entreprise") return pionnier ? PLAFONDS.entreprisePionniere : PLAFONDS.entreprise;
  return pionnier ? PLAFONDS.particulierPionnier : PLAFONDS.particulier;
}
function photosMaxPour(role, pionnier) { return plafondsPour(role, pionnier).photosParBien; }
function typeBienNormalise(typeBien) {
  const s = sansAccents(typeBien || "");
  if (s.includes("lou") || s.includes("loc")) return "location";
  if (s.includes("ven")) return "vente";
  return null;
}
const STATUTS_ACTIFS = ["a-valider", "publiee", "masquee"];
function compterPropositionsActives(propositions) {
  const c = { biensVente: 0, biensLocation: 0, biensNonClasses: 0, biensTotal: 0, evenements: 0 };
  (propositions || []).forEach((p) => {
    if (!p || !STATUTS_ACTIFS.includes(p.statut || "a-valider")) return;
    if (p.type === "bien") {
      c.biensTotal += 1;
      const section = typeBienNormalise(p.champs && p.champs.typeBien);
      if (section === "vente") c.biensVente += 1;
      else if (section === "location") c.biensLocation += 1;
      else c.biensNonClasses += 1;
    } else if (p.type === "evenement") c.evenements += 1;
  });
  return c;
}
const FIN_RAISON = " Pour en proposer un autre, retire d’abord une de tes propositions dans « Mes propositions » ci-dessous.";
function peutProposer(propositions, role, type, champs, pionnier) {
  if (type === "entreprise") return { ok: true, raison: "" };
  const plafonds = plafondsPour(role, pionnier);
  const compteurs = compterPropositionsActives(propositions);
  if (type === "evenement") {
    if (compteurs.evenements >= plafonds.evenements) {
      return { ok: false, raison: role === "entreprise"
        ? "Tu as déjà " + plafonds.evenements + " événements en validation ou publiés. Pour un compte entreprise, la limite est de " + plafonds.evenements + " événements à la fois." + FIN_RAISON
        : pionnier
          ? "Tu as déjà " + plafonds.evenements + " événements en validation ou publiés. Pour un compte particulier pionnier, la limite est de " + plafonds.evenements + " événements à la fois." + FIN_RAISON
          : "Tu as déjà un événement en validation ou publié. Pour un compte particulier, la limite est d'un événement à la fois." + FIN_RAISON };
    }
    return { ok: true, raison: "" };
  }
  if (type === "bien") {
    if (plafonds.biensTotal != null) {
      if (compteurs.biensTotal >= plafonds.biensTotal) {
        return { ok: false, raison: "Tu as déjà " + plafonds.biensTotal + " biens immobiliers en validation ou publiés. Pour un compte entreprise, la limite est de " + plafonds.biensTotal + " biens à la fois." + FIN_RAISON };
      }
      return { ok: true, raison: "" };
    }
    const section = typeBienNormalise(champs && champs.typeBien);
    const prisVente = compteurs.biensVente + compteurs.biensNonClasses;
    const prisLocation = compteurs.biensLocation + compteurs.biensNonClasses;
    const raison = (quoi) => pionnier
      ? "Tu as déjà " + quoi + " en validation ou publiés. Pour un compte particulier pionnier, la limite est de " + plafonds.biensParSection + " biens par section (" + plafonds.biensParSection + " à vendre et " + plafonds.biensParSection + " à louer)." + FIN_RAISON
      : "Tu as déjà " + quoi + " en validation ou publié. Pour un compte particulier, la limite est d’un bien par section (un à vendre et un à louer)." + FIN_RAISON;
    if (section === "vente" && prisVente >= plafonds.biensParSection) {
      return { ok: false, raison: raison(pionnier ? plafonds.biensParSection + " biens à vendre" : "un bien à vendre") };
    }
    if (section === "location" && prisLocation >= plafonds.biensParSection) {
      return { ok: false, raison: raison(pionnier ? plafonds.biensParSection + " biens à louer" : "un bien à louer") };
    }
    if (section === null && (prisVente >= plafonds.biensParSection || prisLocation >= plafonds.biensParSection)) {
      return { ok: false, raison: raison(pionnier ? plafonds.biensParSection + " biens immobiliers" : "un bien immobilier") };
    }
    return { ok: true, raison: "" };
  }
  return { ok: true, raison: "" };
}
function peutRestaurer(propositions, role, proposition, pionnier) {
  if (!proposition) return { ok: true, raison: "" };
  const autres = (propositions || []).filter((p) => p && p.id !== proposition.id);
  return peutProposer(autres, role, proposition.type, proposition.champs, pionnier);
}
function libelleStatut(statut) {
  switch (statut) {
    case "publiee": return "Publiée";
    case "refusee": return "Refusée";
    case "retiree": return "Retirée";
    case "masquee": return "Masquée";
    case "supprimee": return "Supprimée";
    default: return "En validation";
  }
}
function actionsProposition(statut) {
  switch (statut || "a-valider") {
    case "a-valider": return ["supprimer"];
    case "publiee": return ["masquer", "supprimer"];
    case "masquee": return ["republier", "supprimer"];
    case "retiree": return ["supprimer"];
    case "supprimee": return ["restaurer"];
    default: return [];
  }
}
const STATUT_PAR_ACTION = {
  masquer: "masquee", republier: "publiee",
  supprimer: "supprimee", restaurer: "a-valider",
};
function propositionModifiable(p) {
  if (!p) return false;
  if (!["bien", "evenement"].includes(p.type)) return false;
  return ["a-valider", "publiee", "masquee"].includes(p.statut || "a-valider");
}
function propositionAfficheeDansListe(p, maintenant) {
  if (!p || !["refusee", "retiree", "supprimee"].includes(p.statut)) return true;
  const ref = Date.parse(p.derniereActivite || p.cree || "");
  if (Number.isNaN(ref)) return true;
  return maintenant - ref <= 30 * 24 * 60 * 60 * 1000;
}
function titreProposition(type, champs) {
  const c = champs || {};
  if (type === "bien") {
    if (c.ville) return c.typeBien ? c.typeBien + " — " + c.ville : "Bien à " + c.ville;
    return "Bien immobilier";
  }
  return c.nom || LIBELLES_TYPE_PROPOSITION[type] || "Proposition";
}
function dateJJMMAAAAversISO(s) {
  const m = /^(\\d{1,2})\\/(\\d{1,2})\\/(\\d{4})$/.exec(String(s || "").trim());
  if (!m) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return m[3] + "-" + pad(m[2]) + "-" + pad(m[1]);
}
function dateISOversJJMMAAAA(s) {
  const m = /^(\\d{4})-(\\d{1,2})-(\\d{1,2})$/.exec(String(s || "").trim());
  if (!m) return String(s || "").trim();
  const pad = (n) => String(n).padStart(2, "0");
  return pad(m[3]) + "/" + pad(m[2]) + "/" + m[1];
}
function analyserDateJJMMAAAA(s) {
  const m = /^(\\d{1,2})\\/(\\d{1,2})\\/(\\d{4})$/.exec(String(s || "").trim());
  if (!m) return null;
  const jour = parseInt(m[1], 10), mois = parseInt(m[2], 10), annee = parseInt(m[3], 10);
  const dt = new Date(annee, mois - 1, jour);
  if (dt.getFullYear() !== annee || dt.getMonth() !== mois - 1 || dt.getDate() !== jour) return null;
  return { jour, mois, annee };
}
function heureVersStockee(s) {
  const m = /^(\\d{1,2}):(\\d{2})$/.exec(String(s || "").trim());
  if (!m) return String(s || "").trim();
  return parseInt(m[1], 10) + "h" + m[2];
}
function heureStockeeVersInput(s) {
  const m = /^(\\d{1,2})\\s*(?:h|:)\\s*(\\d{1,2})?$/.exec(String(s || "").trim());
  if (!m) return "";
  const pad = (n) => String(n).padStart(2, "0");
  return pad(m[1]) + ":" + pad(m[2] || 0);
}
function nettoyerChampsProposition(type, valeurs) {
  const defs = CHAMPS_PROPOSITION[type] || CHAMPS_PROPOSITION.entreprise;
  const out = {};
  defs.forEach(({ cle }) => {
    const v = String((valeurs && valeurs[cle]) ?? "").trim();
    if (v) out[cle] = v;
  });
  return out;
}
function validerProposition(type, champs) {
  const defs = CHAMPS_PROPOSITION[type] || CHAMPS_PROPOSITION.entreprise;
  const erreurs = {};
  defs.forEach(({ cle, etiquette, requis, choix }) => {
    if (requis && !champs[cle]) erreurs[cle] = "Le champ « " + etiquette + " » est requis.";
    if (choix && champs[cle] && !choix.includes(champs[cle])) {
      erreurs[cle] = "Choisis une des options proposées pour « " + etiquette + " ».";
    }
  });
  if (champs.courriel && !/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(champs.courriel)) {
    erreurs.courriel = "Ce courriel n'a pas l'air valide.";
  }
  if (champs.telephone && String(champs.telephone).replace(/\\D/g, "").length < 7) {
    erreurs.telephone = "Ce numéro semble trop court.";
  }
  if (type === "evenement") {
    if (champs.dateDebut && !analyserDateJJMMAAAA(champs.dateDebut)) {
      erreurs.dateDebut = "Écris la date comme JJ/MM/AAAA (ex. 24/12/2026).";
    }
    if (champs.dateFin && !analyserDateJJMMAAAA(champs.dateFin)) {
      erreurs.dateFin = "Écris la date comme JJ/MM/AAAA (ex. 26/12/2026).";
    }
    const debut = analyserDateJJMMAAAA(champs.dateDebut);
    const fin = analyserDateJJMMAAAA(champs.dateFin);
    if (debut && fin
      && Date.UTC(fin.annee, fin.mois - 1, fin.jour) < Date.UTC(debut.annee, debut.mois - 1, debut.jour)) {
      erreurs.dateFin = "La date de fin est avant la date de début.";
    }
  }
  return { ok: Object.keys(erreurs).length === 0, erreurs };
}
function validerPhotosProp(photos, type) {
  const max = type === "bien"
    ? photosMaxPour(roleEffectif(), !!(profil && profil.pionnier)) : 1;
  if (photos.length > max) {
    return { ok: false, erreur: type === "bien"
      ? "Trop de photos : " + max + " maximum par annonce pour ton compte (tu en as " + photos.length + ")."
      : "Une seule photo par proposition." };
  }
  for (const url of photos) {
    if (!/^https:\\/\\//i.test(String(url).trim())) {
      return { ok: false, erreur: "Chaque photo doit être une adresse qui commence par https://." };
    }
  }
  return { ok: true, erreur: "" };
}
// --- Transport : mêmes champs et validations que l'app ---
const RAYONS_TRANSPORT = [0, 10, 25, 50, 100];
const PLACES_TRANSPORT = [1, 2, 3, 4];
const TYPES_VEHICULE_TRANSPORT = ["Auto", "Camionnette", "VUS", "Moto", "Autre"];
function contientSuiteChiffres(s) {
  return /\\d{7,}/.test(String(s || "").replace(/[\\s().-]/g, ""));
}
function nettoyerChampsTransport(genre, valeurs) {
  const v = valeurs || {};
  const texte = (cle) => String(v[cle] ?? "").trim();
  const nombre = (cle) => {
    const n = Number(String(v[cle] ?? "").replace(",", "."));
    return Number.isFinite(n) ? n : null;
  };
  const out = {};
  if (texte("villeDepart")) out.villeDepart = texte("villeDepart");
  if (texte("villeArrivee")) out.villeArrivee = texte("villeArrivee");
  const rayon = nombre("rayonKm");
  if (rayon !== null) out.rayonKm = rayon;
  if (texte("date")) out.date = texte("date");
  if (genre === "offre") {
    const places = nombre("places");
    if (places !== null) out.places = places;
  }
  if (genre === "demande" && texte("typeVehicule")) out.typeVehicule = texte("typeVehicule");
  if (texte("nomContact")) out.nomContact = texte("nomContact");
  if (texte("telephone")) out.telephone = texte("telephone");
  return out;
}
function validerAnnonceTransport(genre, champs) {
  const erreurs = {};
  const c = champs || {};
  const MSG = "N’inscris pas de numéro de téléphone dans ce champ.";
  if (!c.villeDepart) erreurs.villeDepart = "La ville de départ est requise.";
  if (!c.villeArrivee) erreurs.villeArrivee = "La ville d'arrivée est requise.";
  if (!erreurs.villeDepart && contientSuiteChiffres(c.villeDepart)) erreurs.villeDepart = MSG;
  if (!erreurs.villeArrivee && contientSuiteChiffres(c.villeArrivee)) erreurs.villeArrivee = MSG;
  if (!c.date) erreurs.date = "La date est requise.";
  else if (!analyserDateJJMMAAAA(c.date)) erreurs.date = "Cette date n'a pas l'air valide.";
  if (c.rayonKm === undefined || c.rayonKm === null) erreurs.rayonKm = "Le rayon est requis.";
  else if (!Number.isFinite(c.rayonKm) || c.rayonKm < 0 || c.rayonKm > 500) {
    erreurs.rayonKm = "Le rayon doit être entre 0 et 500 km.";
  }
  if (genre === "offre") {
    if (c.places === undefined || c.places === null) erreurs.places = "Le nombre de places est requis.";
    else if (!Number.isInteger(c.places) || c.places < 1 || c.places > 10) {
      erreurs.places = "Le nombre de places doit être entre 1 et 10.";
    }
  }
  if (genre === "demande" && !c.typeVehicule) {
    erreurs.typeVehicule = "Le type de véhicule est requis (auto, moto…).";
  }
  if (genre === "demande" && c.typeVehicule && !erreurs.typeVehicule
    && contientSuiteChiffres(c.typeVehicule)) erreurs.typeVehicule = MSG;
  if (!c.nomContact) erreurs.nomContact = "Ton nom est requis (il ne sera pas affiché).";
  if (!c.telephone) erreurs.telephone = "Ton téléphone est requis (il ne sera pas affiché).";
  else if (String(c.telephone).replace(/\\D/g, "").length < 7) {
    erreurs.telephone = "Ce numéro n'a pas l'air valide.";
  }
  return { ok: Object.keys(erreurs).length === 0, erreurs };
}
function libelleStatutTransport(statut) {
  switch (statut || "a-valider") {
    case "publiee": return "Publiée";
    case "refusee": return "Refusée";
    case "supprimee": return "Supprimée";
    default: return "En validation";
  }
}

// ---------- état du formulaire ----------
let mesPropositions = [];
let mesAnnoncesTransport = [];
let formType = null;
let propositionEnModification = null;
let photosProp = [];
let etapeForm = 1;
let certificationAction = null;

function estTransport() { return formType === "transport-offre" || formType === "transport-demande"; }
function genreTransport() { return formType === "transport-demande" ? "demande" : "offre"; }
function maxPhotosProp() {
  return formType === "bien"
    ? photosMaxPour(roleEffectif(), !!(profil && profil.pionnier)) : 1;
}
function champHtml(def, valeur) {
  const id = "prop-" + def.cle;
  let saisie;
  if (def.choix) {
    saisie = "<div class=\\"compte-choix\\">" + def.choix.map((option) =>
      "<button type=\\"button\\" data-choix=\\"" + echapper(def.cle) + "\\" data-valeur=\\""
      + echapper(option) + "\\" class=\\""
      + ((valeur || def.defaut) === option ? "actif" : "") + "\\">"
      + echapper(option) + "</button>").join("") + "</div>"
      + "<input type=\\"hidden\\" id=\\"" + id + "\\" value=\\""
      + echapper(valeur || def.defaut || "") + "\\">";
  } else if (def.selecteur === "date") {
    saisie = "<input id=\\"" + id + "\\" type=\\"date\\" value=\\""
      + echapper(dateJJMMAAAAversISO(valeur)) + "\\">";
  } else if (def.selecteur === "heure") {
    saisie = "<input id=\\"" + id + "\\" type=\\"time\\" value=\\""
      + echapper(heureStockeeVersInput(valeur)) + "\\">";
  } else if (def.multiligne) {
    saisie = "<textarea id=\\"" + id + "\\" rows=\\"4\\""
      + (def.max ? " maxlength=\\"" + def.max + "\\"" : "") + ">"
      + echapper(valeur || "") + "</textarea>";
  } else if (def.cle === "telephone" && formType === "entreprise") {
    // Décision de Frédéric (2026-12-27) : le téléphone du
    // formulaire entreprise EST le numéro vérifié du compte,
    // inchangeable. Affiché verrouillé ; valeursFormulaire()
    // force la même valeur à l'envoi.
    const telVerifie = (profil && profil.telVerifieLe && profil.tel)
      ? String(profil.tel) : "";
    saisie = "<input id=\\"" + id + "\\" type=\\"tel\\" value=\\""
      + echapper(telVerifie) + "\\" disabled readonly>"
      + "<p class=\\"compte-note\\">" + (telVerifie
        ? "✓ Numéro vérifié de ton compte — il ne peut pas être changé ici."
        : "Vérifie d’abord ton numéro de téléphone dans la carte « Vérifier mon numéro » ci-dessus : c’est ce numéro vérifié qui partira avec ta proposition.") + "</p>";
  } else {
    saisie = "<input id=\\"" + id + "\\" type=\\"" + (def.type || "text") + "\\""
      + (def.max ? " maxlength=\\"" + def.max + "\\"" : "")
      + " value=\\"" + echapper(valeur || "") + "\\">";
  }
  return "<label for=\\"" + id + "\\">" + echapper(def.etiquette)
    + (def.requis ? " *" : "") + "</label>" + saisie
    + "<p class=\\"compte-erreur\\" id=\\"erreur-" + def.cle + "\\" role=\\"alert\\" hidden></p>";
}
function pastillesHtml(cle, options, valeur) {
  return "<div class=\\"compte-choix\\">" + options.map((o) =>
    "<button type=\\"button\\" data-choix=\\"" + cle + "\\" data-valeur=\\""
    + echapper(o.valeur) + "\\" class=\\"" + (String(valeur) === String(o.valeur) ? "actif" : "")
    + "\\">" + echapper(o.texte) + "</button>").join("") + "</div>"
    + "<input type=\\"hidden\\" id=\\"prop-" + cle + "\\" value=\\"" + echapper(valeur) + "\\">";
}
function brancherChoix(zone) {
  zone.querySelectorAll("button[data-choix]").forEach((b) => {
    b.addEventListener("click", () => {
      const cle = b.dataset.choix;
      $("prop-" + cle).value = b.dataset.valeur;
      zone.querySelectorAll("button[data-choix=\\"" + cle + "\\"]").forEach((x) =>
        x.classList.toggle("actif", x === b));
      if (cle === "typeVehiculeChoix") {
        $("prop-typeVehicule-precision-zone").hidden = b.dataset.valeur !== "Autre";
      }
      majLimiteForm();
    });
  });
}
function valeursFormulaire() {
  const valeurs = {};
  if (estTransport()) {
    const lire = (cle) => { const el = $("prop-" + cle); return el ? el.value : ""; };
    valeurs.villeDepart = lire("villeDepart");
    valeurs.villeArrivee = lire("villeArrivee");
    valeurs.rayonKm = lire("rayonKm");
    valeurs.date = dateISOversJJMMAAAA(lire("date"));
    if (genreTransport() === "offre") valeurs.places = lire("places");
    else {
      const choix = lire("typeVehiculeChoix");
      valeurs.typeVehicule = choix === "Autre" ? lire("typeVehiculePrecision") : choix;
    }
    valeurs.nomContact = lire("nomContact");
    valeurs.telephone = (profil && profil.telVerifieLe && profil.tel)
      ? String(profil.tel) : "";
    return valeurs;
  }
  (CHAMPS_PROPOSITION[formType] || []).forEach((def) => {
    const el = $("prop-" + def.cle);
    let v = el ? el.value : "";
    // Entreprise : jamais une valeur tapée, toujours le
    // numéro vérifié du compte (décision du 2026-12-27).
    if (formType === "entreprise" && def.cle === "telephone") {
      v = (profil && profil.telVerifieLe && profil.tel)
        ? String(profil.tel) : "";
    }
    if (def.selecteur === "date") v = v ? dateISOversJJMMAAAA(v) : "";
    if (def.selecteur === "heure") v = v ? heureVersStockee(v) : "";
    valeurs[def.cle] = v;
  });
  return valeurs;
}
function afficherErreursForm(erreurs) {
  document.querySelectorAll("#form-proposition .compte-erreur[id^='erreur-']")
    .forEach((el) => { el.hidden = true; el.textContent = ""; });
  Object.keys(erreurs || {}).forEach((cle) => {
    const el = $("erreur-" + cle);
    if (el) { el.textContent = erreurs[cle]; el.hidden = false; }
  });
}
function majLimiteForm() {
  const bandeau = $("form-prop-limite");
  if (estTransport() || propositionEnModification || !formType) {
    bandeau.hidden = true;
    $("form-prop-envoyer").disabled = false;
    return;
  }
  const controle = peutProposer(mesPropositions, roleEffectif(), formType,
    valeursFormulaire(), !!(profil && profil.pionnier));
  bandeau.hidden = controle.ok;
  bandeau.textContent = controle.ok ? "" : "⚠️ " + controle.raison;
  $("form-prop-envoyer").disabled = !controle.ok;
}
function afficherEtape(n) {
  etapeForm = n;
  $("form-prop-etape1").hidden = n !== 1;
  $("form-prop-etape2").hidden = n !== 2;
  $("form-prop-continuer").hidden = n !== 1;
  $("form-prop-envoyer").hidden = n !== 2;
  $("form-prop-retour-etape").hidden = n !== 2;
  $("form-prop-progression").textContent = "Étape " + n + " sur 2";
  $("form-prop-barre").style.width = n === 1 ? "50%" : "100%";
  majLimiteForm();
}
function afficherPhotosProp() {
  const max = maxPhotosProp();
  $("form-prop-photos-titre").textContent = formType === "bien"
    ? "Photos du bien (" + photosProp.length + "/" + max + ")"
    : formType === "evenement" ? "Photo de l'événement" : "Photo de l'entreprise";
  $("form-prop-photos-note").textContent = formType === "bien"
    ? "Montre la maison ou l'appartement : jusqu'à " + max + " photos pour ton type de compte. La première sera la photo principale de l'annonce."
    : formType === "evenement"
      ? "Elle apparaîtra sur la fiche de l'événement, dans l'onglet Sorties."
      : "Elle apparaîtra sur la fiche de ton entreprise dans le répertoire.";
  $("form-prop-photos").innerHTML = photosProp.length === 0
    ? "<p class=\\"compte-note\\">Aucune photo pour le moment.</p>"
    : photosProp.map((p, i) =>
      "<figure><img src=\\"" + echapper(p.url) + "\\" alt=\\"\\">"
      + "<figcaption>" + (formType === "bien" && i === 0 ? "Photo principale" : "Photo " + (i + 1))
      + "</figcaption><button type=\\"button\\" data-retirer-photo-prop=\\"" + i
      + "\\">Retirer</button></figure>").join("");
  $("form-prop-photos").querySelectorAll("button[data-retirer-photo-prop]")
    .forEach((b) => b.addEventListener("click", async () => {
      const i = Number(b.dataset.retirerPhotoProp);
      const retiree = photosProp[i];
      photosProp.splice(i, 1);
      afficherPhotosProp();
      // Seule une photo téléversée à l'instant, pas encore envoyée,
      // est effacée du Storage ; une photo déjà jointe à la
      // proposition reste en place jusqu'à la ré-approbation.
      if (retiree && retiree.nouvelle) {
        try { await deleteObject(ref(storage, retiree.url)); } catch (e) { /* déjà partie */ }
      }
    }));
  const ajouter = $("form-prop-photo-ajouter");
  ajouter.hidden = photosProp.length >= max;
  ajouter.textContent = formType === "bien" ? "Ajouter des photos" : "Ajouter une photo";
  $("form-prop-photo-fichier").multiple = formType === "bien";
}
function ouvrirFormulaire(type, proposition, typeBienPreset) {
  if (!utilisateur) return;
  if (type === "entreprise" && !entrepriseValidee()) {
    montrer("mes-propositions-erreur",
      "L'inscription d'une entreprise se fait depuis un compte entreprise validé, comme dans l'application.");
    return;
  }
  formType = type;
  propositionEnModification = proposition || null;
  photosProp = proposition && Array.isArray(proposition.photos)
    ? proposition.photos.filter((u) => typeof u === "string" && u.trim())
        .map((url) => ({ url, nouvelle: false }))
    : [];
  montrer("form-prop-erreur", ""); montrer("form-prop-succes", "");
  montrer("form-prop-photo-erreur", "");
  const prenom = (profil && profil.prenom) || "";
  if (estTransport()) {
    const genre = genreTransport();
    $("form-prop-titre").textContent = genre === "offre"
      ? "Vous avez de la place pour transporter un véhicule? Créez votre annonce"
      : "Vous voulez faire transporter votre véhicule? Créez votre annonce";
    $("form-prop-intro").textContent =
      "Elle sera publiée après validation par notre équipe, sans ton nom ni ton téléphone.";
    $("form-prop-etape1").innerHTML =
      "<label for=\\"prop-villeDepart\\">Ville de départ *</label>"
      + "<input id=\\"prop-villeDepart\\" type=\\"text\\" maxlength=\\"120\\" placeholder=\\"Ex. : Montréal\\">"
      + "<p class=\\"compte-erreur\\" id=\\"erreur-villeDepart\\" role=\\"alert\\" hidden></p>"
      + "<label for=\\"prop-villeArrivee\\">Ville d'arrivée *</label>"
      + "<input id=\\"prop-villeArrivee\\" type=\\"text\\" maxlength=\\"120\\" placeholder=\\"Ex. : Fort Lauderdale\\">"
      + "<p class=\\"compte-erreur\\" id=\\"erreur-villeArrivee\\" role=\\"alert\\" hidden></p>"
      + "<label>Rayon (km) — pour aller chercher / livrer le véhicule</label>"
      + pastillesHtml("rayonKm", RAYONS_TRANSPORT.map((r) => ({
          valeur: String(r), texte: r === 0 ? "Sur place" : r + " km" })), "50")
      + "<p class=\\"compte-erreur\\" id=\\"erreur-rayonKm\\" role=\\"alert\\" hidden></p>"
      + "<label for=\\"prop-date\\">Date *</label>"
      + "<input id=\\"prop-date\\" type=\\"date\\">"
      + "<p class=\\"compte-erreur\\" id=\\"erreur-date\\" role=\\"alert\\" hidden></p>"
      + (genre === "offre"
        ? "<label>Places libres sur la remorque *</label>"
          + pastillesHtml("places", PLACES_TRANSPORT.map((p) => ({
              valeur: String(p), texte: String(p) })), "1")
          + "<p class=\\"compte-erreur\\" id=\\"erreur-places\\" role=\\"alert\\" hidden></p>"
        : "<label>Type de véhicule *</label>"
          + pastillesHtml("typeVehiculeChoix", TYPES_VEHICULE_TRANSPORT.map((t) => ({
              valeur: t, texte: t })), "")
          + "<div id=\\"prop-typeVehicule-precision-zone\\" hidden>"
          + "<label for=\\"prop-typeVehiculePrecision\\">Précise le type de véhicule</label>"
          + "<input id=\\"prop-typeVehiculePrecision\\" type=\\"text\\" maxlength=\\"80\\" placeholder=\\"Précise : ex. remorque fermée, triporteur…\\">"
          + "</div>"
          + "<p class=\\"compte-erreur\\" id=\\"erreur-typeVehicule\\" role=\\"alert\\" hidden></p>");
    const verifie = !!(profil && profil.telVerifieLe && profil.tel);
    $("form-prop-photos-zone").hidden = true;
    $("form-prop-contact-zone").innerHTML =
      "<p class=\\"compte-note\\">" + (entrepriseValidee()
        ? "🏢 Tu publies comme entreprise validée : ton nom et ton numéro seront visibles par les membres de FrancoPhare."
        : "🔒 Ton nom et ton téléphone ne sont JAMAIS affichés. Ils ne sont montrés qu'à un compte entreprise validé par notre équipe qui appuie sur « Contacter ».")
      + "</p>"
      + "<label for=\\"prop-nomContact\\">Ton nom *</label>"
      + "<input id=\\"prop-nomContact\\" type=\\"text\\" maxlength=\\"200\\" value=\\""
      + echapper(prenom) + "\\">"
      + "<p class=\\"compte-erreur\\" id=\\"erreur-nomContact\\" role=\\"alert\\" hidden></p>"
      + "<label for=\\"prop-telephone\\">Ton téléphone *</label>"
      + (verifie
        ? "<input id=\\"prop-telephone\\" type=\\"tel\\" value=\\""
          + echapper(profil.tel) + "\\" disabled>"
          + "<p class=\\"compte-note\\">✓ Numéro vérifié — c’est celui de ton profil, il n’est jamais affiché publiquement.</p>"
        : "<p class=\\"compte-note\\">Vérifie d’abord ton numéro de téléphone dans la carte « Vérifier mon numéro » ci-dessus : le numéro de l’annonce sera celui, vérifié, de ton profil.</p>")
      + "<p class=\\"compte-erreur\\" id=\\"erreur-telephone\\" role=\\"alert\\" hidden></p>";
    $("form-prop-envoyer").textContent = "Envoyer mon annonce";
  } else {
    const defs = CHAMPS_PROPOSITION[type];
    $("form-prop-titre").textContent = propositionEnModification
      ? (type === "bien" ? "Modifier mon bien immobilier" : "Modifier mon événement")
      : (type === "bien" && typeBienPreset
          ? "Mettre votre propriété " + (typeBienPreset === "À louer" ? "à louer" : "à vendre")
          : TITRES_PROPOSITION[type]);
    $("form-prop-intro").textContent = propositionEnModification
      ? "Corrige ce qui a changé, puis enregistre : ta proposition repart en validation, et la version actuelle de ton annonce reste visible dans le guide jusqu’à la ré-approbation de notre équipe."
      : "Ton compte est rattaché à la proposition. Elle part en validation : rien n’est publié sans la relecture de notre équipe.";
    const valeurs = {};
    defs.forEach((def) => {
      let v = propositionEnModification
        ? String((proposition.champs || {})[def.cle] ?? "")
        : (def.cle === "typeBien" && typeBienPreset ? typeBienPreset : (def.defaut || ""));
      if (!propositionEnModification && !v) {
        if (def.cle === "votreNom" || def.cle === "contact") v = prenom;
        if (def.cle === "telephone") v = (type === "entreprise")
          ? ((profil && profil.telVerifieLe && profil.tel) ? String(profil.tel) : "")
          : ((profil && profil.tel) || "");
        if (def.cle === "courriel") v = utilisateur.email || "";
      }
      valeurs[def.cle] = v;
    });
    $("form-prop-etape1").innerHTML =
      defs.map((def) => champHtml(def, valeurs[def.cle])).join("");
    $("form-prop-photos-zone").hidden = false;
    $("form-prop-contact-zone").innerHTML = "";
    $("form-prop-envoyer").textContent = propositionEnModification
      ? "Enregistrer les modifications" : "Envoyer ma proposition";
    afficherPhotosProp();
  }
  brancherChoix($("form-proposition"));
  afficherEtape(1);
  $("zone-formulaire-proposition").hidden = false;
  $("zone-formulaire-proposition").scrollIntoView({ behavior: "smooth" });
}
function fermerFormulaire() {
  $("zone-formulaire-proposition").hidden = true;
  formType = null;
  propositionEnModification = null;
  photosProp = [];
}
document.querySelectorAll("button[data-proposer]").forEach((b) => {
  b.addEventListener("click", () => ouvrirFormulaire(b.dataset.proposer, null));
});
// Boutons « Mettre votre propriété à vendre / à louer » de la page
// Immobilier (2027-01-01) : connecté = formulaire direct, type
// préréglé ; pas connecté = la page Compte montre connexion /
// création, et le formulaire s'ouvre après la connexion.
let proposerDemandeTraite = false;
function traiterProposerDemande() {
  if (proposerDemandeTraite || !utilisateur || courrielAConfirmer()) return;
  const params = new URLSearchParams(location.search);
  if (params.get("proposer") !== "bien") return;
  proposerDemandeTraite = true;
  ouvrirFormulaire("bien", null,
    params.get("type") === "louer" ? "À louer" : "À vendre");
}
$("inscrire-entreprise-bouton").addEventListener("click", () =>
  ouvrirFormulaire("entreprise", null));
$("form-prop-annuler").addEventListener("click", fermerFormulaire);
$("form-prop-retour-etape").addEventListener("click", () => afficherEtape(1));
$("form-prop-continuer").addEventListener("click", () => {
  montrer("form-prop-erreur", "");
  const valeurs = valeursFormulaire();
  let erreurs = {};
  if (estTransport()) {
    const champs = nettoyerChampsTransport(genreTransport(), valeurs);
    erreurs = validerAnnonceTransport(genreTransport(), champs).erreurs;
    // Le contact se remplit à l'étape 2 : pas encore exigé ici.
    delete erreurs.nomContact;
    delete erreurs.telephone;
  } else {
    erreurs = validerProposition(formType,
      nettoyerChampsProposition(formType, valeurs)).erreurs;
  }
  afficherErreursForm(erreurs);
  if (Object.keys(erreurs).length > 0) {
    montrer("form-prop-erreur", "Certains champs sont à corriger avant de continuer.");
    return;
  }
  afficherEtape(2);
});
$("form-prop-photo-ajouter").addEventListener("click", () =>
  $("form-prop-photo-fichier").click());
$("form-prop-photo-fichier").addEventListener("change", async (ev) => {
  const fichiers = Array.from(ev.target.files || []);
  ev.target.value = "";
  if (fichiers.length === 0 || !utilisateur || estTransport()) return;
  montrer("form-prop-photo-erreur", "");
  const types = ["image/jpeg", "image/jpg", "image/png", "image/webp", "image/heic"];
  const reste = maxPhotosProp() - photosProp.length;
  if (reste <= 0) return;
  occuper("form-prop-photo-ajouter", true, "Téléversement…");
  try {
    for (const fichier of fichiers.slice(0, reste)) {
      if (!types.includes(fichier.type)) {
        montrer("form-prop-photo-erreur",
          "Ce fichier n'est pas une photo acceptée (JPEG, PNG, WebP ou HEIC).");
        continue;
      }
      if (fichier.size >= 10 * 1024 * 1024) {
        montrer("form-prop-photo-erreur", "Cette photo est trop lourde : 10 Mo maximum.");
        continue;
      }
      const dossier = formType === "bien" ? "photos-biens" : "photos-propositions";
      const chemin = dossier + "/" + utilisateur.uid + "/"
        + Date.now() + "-" + photosProp.length + ".jpg";
      const reference = ref(storage, chemin);
      await uploadBytes(reference, fichier,
        { contentType: fichier.type || "image/jpeg" });
      const url = await getDownloadURL(reference);
      photosProp.push({ url, nouvelle: true });
      afficherPhotosProp();
    }
  } catch (e) {
    montrer("form-prop-photo-erreur",
      "Une photo n'a pas pu être envoyée. Elle ne partira pas avec la proposition : retire-la et réessaie, ou envoie sans elle.");
  } finally {
    occuper("form-prop-photo-ajouter", false);
    afficherPhotosProp();
  }
});
async function envoyerProposition(certifieLe) {
  const valeurs = valeursFormulaire();
  const propres = nettoyerChampsProposition(formType, valeurs);
  const urls = photosProp.map((p) => p.url);
  const maintenant = new Date().toISOString();
  if (propositionEnModification) {
    await updateDoc(doc(db, "propositions", propositionEnModification.id), {
      champs: propres, photos: urls, statut: "a-valider",
      derniereActivite: maintenant,
    });
  } else {
    const document_ = {
      uid: utilisateur.uid, type: formType, champs: propres,
      statut: "a-valider", cree: maintenant, derniereActivite: maintenant,
    };
    if (urls.length > 0) document_.photos = urls;
    if (certifieLe) document_.certifieLe = certifieLe;
    await addDoc(collection(db, "propositions"), document_);
  }
  await signalerModeration("proposition");
}
async function envoyerTransport() {
  const genre = genreTransport();
  const champs = nettoyerChampsTransport(genre, valeursFormulaire());
  const maintenant = new Date().toISOString();
  const document_ = {
    uid: utilisateur.uid, genre, champs, statut: "a-valider",
    cree: maintenant, derniereActivite: maintenant,
  };
  if (profil && profil.pionnier) document_.auteurPionnier = true;
  await addDoc(collection(db, "annoncesTransport"), document_);
  await signalerModeration("transport");
}
$("form-proposition").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (!utilisateur || !formType) return;
  montrer("form-prop-erreur", ""); montrer("form-prop-succes", "");
  const valeurs = valeursFormulaire();
  if (estTransport()) {
    if (!(profil && profil.telVerifieLe && profil.tel)) {
      montrer("form-prop-erreur",
        "Pour publier une annonce Transport, vérifie d’abord ton numéro de téléphone dans la carte « Vérifier mon numéro » ci-dessus : le numéro de l’annonce est celui, vérifié, de ton profil.");
      return;
    }
    const champs = nettoyerChampsTransport(genreTransport(), valeurs);
    const validation = validerAnnonceTransport(genreTransport(), champs);
    if (!validation.ok) {
      const erreurs = { ...validation.erreurs };
      if (genreTransport() === "demande"
        && $("prop-typeVehiculeChoix").value === "Autre"
        && !$("prop-typeVehiculePrecision").value.trim() && erreurs.typeVehicule) {
        erreurs.typeVehicule = "Précise le type de véhicule.";
      }
      afficherErreursForm(erreurs);
      montrer("form-prop-erreur", "Certains champs sont à corriger avant l’envoi.");
      if (erreurs.villeDepart || erreurs.villeArrivee || erreurs.date
        || erreurs.rayonKm || erreurs.places || erreurs.typeVehicule) afficherEtape(1);
      return;
    }
  } else {
    const propres = nettoyerChampsProposition(formType, valeurs);
    const validation = validerProposition(formType, propres);
    if (!validation.ok) {
      afficherErreursForm(validation.erreurs);
      montrer("form-prop-erreur", "Certains champs sont à corriger avant l’envoi.");
      afficherEtape(1);
      return;
    }
    const controlePhotos = validerPhotosProp(photosProp.map((p) => p.url), formType);
    if (!controlePhotos.ok) {
      montrer("form-prop-erreur", controlePhotos.erreur);
      return;
    }
    if (!propositionEnModification) {
      const controle = peutProposer(mesPropositions, roleEffectif(), formType,
        propres, !!(profil && profil.pionnier));
      if (!controle.ok) {
        montrer("form-prop-erreur", "⚠️ " + controle.raison);
        return;
      }
    }
  }
  const faireEnvoi = async (certifieLe) => {
    occuper("form-prop-envoyer", true, "Envoi…");
    try {
      if (estTransport()) {
        await envoyerTransport();
        montrer("form-prop-succes",
          "✅ Annonce envoyée ! Elle sera publiée après validation par notre équipe.");
        chargerMesAnnoncesTransport();
      } else {
        await envoyerProposition(certifieLe);
        montrer("form-prop-succes", propositionEnModification
          ? "✅ Modification envoyée : ta modification est en validation, notre équipe la relit avant de l’appliquer au guide. En attendant, la version actuelle de ton annonce reste visible telle quelle. Tu peux suivre son statut dans « Mes propositions » ci-dessous."
          : "✅ Proposition envoyée : ta proposition est en validation, notre équipe la relit avant de l’ajouter au guide. Tu peux suivre son statut dans « Mes propositions » ci-dessous.");
        chargerMesPropositions();
      }
      photosProp = photosProp.map((p) => ({ ...p, nouvelle: false }));
    } catch (e) {
      const code = (e && e.code) || "";
      montrer("form-prop-erreur", code === "permission-denied"
        ? "L'envoi a été refusé. Reconnecte-toi, puis réessaie."
        : "L'envoi n'a pas abouti. Réessaie dans un moment.");
    } finally {
      occuper("form-prop-envoyer", false);
      $("form-prop-envoyer").textContent = estTransport()
        ? "Envoyer mon annonce"
        : propositionEnModification
          ? "Enregistrer les modifications" : "Envoyer ma proposition";
      majLimiteForm();
    }
  };
  // Certification : fiche d'entreprise seulement, comme l'app.
  if (formType === "entreprise" && !propositionEnModification) {
    certificationAction = () => faireEnvoi(new Date().toISOString());
    $("certification").hidden = false;
    return;
  }
  await faireEnvoi(null);
});

// ---------- Mes propositions ----------
const TEXTES_ACTION_PROPOSITION = {
  masquer: {
    titre: "Masquer cette annonce ?",
    corps: "Elle ne paraîtra plus dans le guide, mais tout est conservé : tu pourras la republier telle quelle, sans refaire l’annonce. Notre équipe la retirera du guide à son prochain passage.",
    succes: "Annonce masquée.",
    echec: "Le masquage n'a pas abouti. Réessaie dans un moment.",
  },
  republier: {
    titre: "Republier cette annonce ?",
    corps: "Elle reparaîtra dans le guide telle quelle, dès le prochain passage de notre équipe.",
    succes: "Annonce republiée.",
    echec: "La republication n'a pas abouti. Réessaie dans un moment.",
  },
  supprimer: {
    titre: "Supprimer cette annonce ?",
    corps: "Elle sera retirée du guide immédiatement. Pendant 30 jours, tu pourras la restaurer depuis « Mes propositions » ; passé ce délai, elle sera effacée pour de bon. La suppression libère une place dans tes limites.",
    succes: "Annonce supprimée.",
    echec: "La suppression n'a pas abouti. Réessaie dans un moment.",
  },
  restaurer: {
    titre: "Restaurer cette annonce ?",
    corps: "Elle repartira en validation. Notre équipe la vérifiera, puis elle reparaîtra dans le guide dès son approbation.",
    succes: "Annonce restaurée — elle est de retour en validation.",
    echec: "La restauration n'a pas abouti. Réessaie dans un moment.",
  },
};
const LIBELLES_ACTION_PROPOSITION = {
  masquer: "Masquer", republier: "Republier",
  supprimer: "Supprimer", restaurer: "Restaurer",
};
function dateMembre(iso) {
  const d = new Date(iso || "");
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("fr-CA", { day: "numeric", month: "long", year: "numeric" });
}
async function chargerMesPropositions() {
  if (!utilisateur) return;
  const zone = $("mes-propositions-liste");
  try {
    const snap = await getDocs(query(collection(db, "propositions"),
      where("uid", "==", utilisateur.uid)));
    mesPropositions = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
    mesPropositions.sort((a, b) =>
      String(b.cree || "").localeCompare(String(a.cree || "")));
    const visibles = mesPropositions.filter((p) =>
      propositionAfficheeDansListe(p, Date.now()));
    if (visibles.length === 0) {
      zone.innerHTML = "<p class=\\"compte-note\\">"
        + (estEntreprise()
          ? "Aucune proposition pour le moment. Propose un événement ou un bien immobilier ci-dessus, ou inscris une entreprise depuis ton Espace entreprise."
          : "Aucune proposition pour le moment. Propose un événement ou un bien immobilier ci-dessus.")
        + "</p>";
      majLimiteForm();
      return;
    }
    zone.innerHTML = "<ul class=\\"compte-resultats\\">" + visibles.map((p) => {
      const actions = actionsProposition(p.statut);
      const boutons = [];
      if (propositionModifiable(p)) {
        boutons.push("<button type=\\"button\\" data-modifier-prop=\\"" + echapper(p.id)
          + "\\">Modifier</button>");
      }
      actions.forEach((action) => {
        boutons.push("<button type=\\"button\\" data-action-prop=\\"" + action
          + "\\" data-id-prop=\\"" + echapper(p.id) + "\\""
          + (action === "supprimer" ? " class=\\"danger\\"" : "") + ">"
          + LIBELLES_ACTION_PROPOSITION[action] + "</button>");
      });
      return "<li><span class=\\"nom\\">"
        + echapper((EMOJIS_TYPE_PROPOSITION[p.type] || "📋") + " "
          + titreProposition(p.type, p.champs)) + "</span>"
        + " <span class=\\"compte-statut\\">" + echapper(libelleStatut(p.statut)) + "</span>"
        + "<div class=\\"meta\\">"
        + echapper(LIBELLES_TYPE_PROPOSITION[p.type] || "Proposition")
        + (p.cree ? " · envoyée le " + echapper(dateMembre(p.cree)) : "")
        + "</div>"
        + (p.statut === "masquee"
          ? "<div class=\\"meta\\">Invisible dans le guide — tout est conservé, tu peux la republier telle quelle.</div>" : "")
        + (p.statut === "supprimee"
          ? "<div class=\\"meta\\">Supprimée du guide — tu peux la restaurer pendant 30 jours ; elle repartira en validation avant de reparaître.</div>" : "")
        + (boutons.length
          ? "<div class=\\"compte-actions\\">" + boutons.join("") + "</div>" : "")
        + "</li>";
    }).join("") + "</ul>";
    zone.querySelectorAll("button[data-modifier-prop]").forEach((b) =>
      b.addEventListener("click", () => {
        const p = mesPropositions.find((x) => x.id === b.dataset.modifierProp);
        if (p) ouvrirFormulaire(p.type, p);
      }));
    zone.querySelectorAll("button[data-action-prop]").forEach((b) =>
      b.addEventListener("click", () => {
        const p = mesPropositions.find((x) => x.id === b.dataset.idProp);
        if (p) actionProposition(p, b.dataset.actionProp);
      }));
    majLimiteForm();
  } catch (e) {
    zone.innerHTML = "<p class=\\"compte-note\\">Impossible de charger tes propositions pour le moment. Vérifie ta connexion — elles restent enregistrées.</p>";
  }
}
async function actionProposition(p, action) {
  montrer("mes-propositions-erreur", ""); montrer("mes-propositions-succes", "");
  const textes = TEXTES_ACTION_PROPOSITION[action];
  if (!textes) return;
  if (action === "restaurer") {
    const controle = peutRestaurer(mesPropositions, roleEffectif(), p,
      !!(profil && profil.pionnier));
    if (!controle.ok) {
      montrer("mes-propositions-erreur", controle.raison);
      return;
    }
  }
  if (!window.confirm(textes.titre + "\\n\\n" + textes.corps)) return;
  try {
    const maintenant = new Date().toISOString();
    if (action === "restaurer") {
      await updateDoc(doc(db, "propositions", p.id), {
        statut: STATUT_PAR_ACTION.restaurer, derniereActivite: maintenant,
      });
      await signalerModeration("proposition");
    } else {
      const statut = STATUT_PAR_ACTION[action];
      await updateDoc(doc(db, "propositions", p.id), {
        statut, derniereActivite: maintenant,
      });
      // État public recopié, comme l'app : l'annonce publiée
      // correspondante se cache aussitôt dans le guide.
      await setDoc(doc(db, "etatsPropositions", p.id),
        { statut, maj: maintenant });
    }
    montrer("mes-propositions-succes", "✅ " + textes.succes);
    chargerMesPropositions();
  } catch (e) {
    montrer("mes-propositions-erreur", textes.echec);
  }
}

// ---------- Mes annonces transport ----------
async function chargerMesAnnoncesTransport() {
  if (!utilisateur) return;
  const zone = $("mes-annonces-transport-liste");
  try {
    const snap = await getDocs(query(collection(db, "annoncesTransport"),
      where("uid", "==", utilisateur.uid)));
    mesAnnoncesTransport = snap.docs.map((d) => ({ id: d.id, ...d.data() }));
    mesAnnoncesTransport.sort((a, b) =>
      String(b.derniereActivite || "").localeCompare(String(a.derniereActivite || "")));
    if (mesAnnoncesTransport.length === 0) {
      zone.innerHTML = "<p class=\\"compte-note\\">Aucune annonce transport pour le moment. Crée-en une dans la carte « Proposer » ci-dessus.</p>";
      return;
    }
    zone.innerHTML = "<ul class=\\"compte-resultats\\">"
      + mesAnnoncesTransport.map((a) => {
        const c = a.champs || {};
        return "<li><span class=\\"nom\\">"
          + echapper((c.villeDepart || "?") + " → " + (c.villeArrivee || "?"))
          + "</span> <span class=\\"compte-statut\\">"
          + echapper(libelleStatutTransport(a.statut)) + "</span>"
          + "<div class=\\"meta\\">"
          + echapper(a.genre === "demande"
            ? "Je veux faire transporter mon véhicule"
            : "J'ai de la place pour transporter un véhicule")
          + " · 📅 " + echapper(c.date || "—") + "</div>"
          + (a.statut !== "supprimee"
            ? "<div class=\\"compte-actions\\"><button type=\\"button\\" class=\\"danger\\" data-supprimer-transport=\\""
              + echapper(a.id) + "\\">Supprimer</button></div>" : "")
          + "</li>";
      }).join("") + "</ul>";
    zone.querySelectorAll("button[data-supprimer-transport]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!window.confirm("Supprimer cette annonce ?\\n\\nElle ne sera plus affichée.")) return;
        montrer("mes-annonces-transport-erreur", "");
        montrer("mes-annonces-transport-succes", "");
        try {
          await updateDoc(doc(db, "annoncesTransport", b.dataset.supprimerTransport), {
            statut: "supprimee", derniereActivite: new Date().toISOString(),
          });
          try {
            await deleteDoc(doc(db, "transportPublic", b.dataset.supprimerTransport));
          } catch (e) { /* copie publique absente : rien à retirer */ }
          montrer("mes-annonces-transport-succes", "✅ Annonce supprimée.");
          chargerMesAnnoncesTransport();
        } catch (e) {
          montrer("mes-annonces-transport-erreur",
            "Suppression impossible. Réessaie dans un moment.");
        }
      }));
  } catch (e) {
    zone.innerHTML = "<p class=\\"compte-note\\">Impossible de charger tes annonces pour le moment. Vérifie ta connexion — rien n'est perdu.</p>";
  }
}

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
    global BANDEAU_HTML
    BANDEAU_HTML = construire_bandeau(config)

    slugs = Slugs()
    entreprises = []
    ids_fiches = fiche_ids_app(rep)
    for r, fiche_id in zip(rep, ids_fiches):
        nom = (r.get("Name") or "").strip()
        if not nom:
            continue
        photos = []
        for cle in ("Image", "Image 2", "Image 3", "Image 4", "Image 5"):
            u = (r.get(cle) or "").strip()
            if cle == "Image" and not u:
                u = (r.get("Lien Image") or "").strip()
            if u and u not in photos:
                photos.append(u)
        entreprises.append({
            "fiche_id": fiche_id,
            "heures": (r.get("Heures") or "").strip(),
            "photos": photos[:5],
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
    combos = {k: sorted(v, key=lambda e: (not a_photo(e), not e["pionnier"], not e["verifie"], e["nom"]))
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

    # Annonces immobilières parsées tôt : les fiches agents
    # vérifiés pionniers montrent leurs propriétés en bas de page
    # (demande de Frédéric, 2027-01-01).
    annonces = []
    sl_imm = Slugs()
    for r, kind in [(r, "vendre") for r in ven] + [(r, "louer") for r in lou]:
        nom = (r.get("Nom de la propriété") or "").strip()
        if not nom:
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
            "statut": (r.get("Statut") or "").strip().lower(),
            "fiche_agent": (r.get("Fiche agent") or "").strip(),
            "verifie": (r.get("Vérifié") or "").strip().lower() == "oui",
            "pionnier": (r.get("Pionnier") or "").strip().lower() == "oui",
            "lien_fb": (r.get("Lien Facebook") or "").strip(),
            "photos": photos,
        })
    # Annonces sans photo retirées de l'affichage (demande de
    # Frédéric, 2027-01-01) ; les lignes restent au classeur.
    annonces = [a for a in annonces if a["photos"]]
    for a in annonces:
        a["slug"] = sl_imm.unique(a["nom"])
    # Annonces avec photo en premier (demande de Frédéric, 2027-01-01)
    # Vendues/louées affichées avec bandeau, après les disponibles
    # (demande de Frédéric, 2027-01-01).
    def _tri_annonce(a):
        # Pionnier puis vérifié sortent en avant (Frédéric, 2027-01-01).
        return (1 if a["statut"] in ("vendu", "loué", "loue") else 0,
                0 if a["pionnier"] else 1,
                0 if a["verifie"] else 1,
                0 if a["photos"] else 1)
    vendre = sorted((a for a in annonces if a["kind"] == "vendre"),
                    key=_tri_annonce)
    louer = sorted((a for a in annonces if a["kind"] == "louer"),
                   key=_tri_annonce)

    def bandeau(a):
        if a["statut"] == "vendu":
            return '<span class="bandeau-vendu">VENDU</span>'
        if a["statut"] in ("loué", "loue"):
            return '<span class="bandeau-vendu">LOUÉ</span>'
        return ""

    def badges_annonce(a):
        # Logo pionnier (le petit phare) et crochet vert vérifié sur
        # la photo, pour que ça ressorte (Frédéric, 2027-01-01).
        morceaux = ""
        if a["pionnier"]:
            morceaux += '<img class="phare" src="/badge-pionnier.png" alt="Pionnier" title="Entreprise pionnière">'
        if a["verifie"]:
            morceaux += '<span class="verifie-pastille">✓ Vérifié</span>'
        return f'<span class="badges-annonce">{morceaux}</span>' if morceaux else ""

    def carte_annonce(a):
        img = visuel(a["photos"][0], a["nom"]) if a["photos"] else visuel("", a["nom"])
        if bandeau(a) or badges_annonce(a):
            img = f'<span class="photo-bandeau">{img}{badges_annonce(a)}{bandeau(a)}</span>'
        p = prix_fmt(a["prix"], a["unite"])
        meta = " · ".join(x for x in [
            a["ville"], f"{a['chambres']} ch." if a["chambres"] else "",
            "55 ans et +" if a["plus55"] else ""] if x)
        return (f'<a class="carte" href="/immobilier/{a["slug"]}.html">{img}'
                f'<span class="cat">{ech(p) if p else "Prix sur demande"}</span>'
                f'<h3>{ech(a["nom"])}</h3><p class="ville">{ech(meta)}</p></a>')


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
        if e.get("heures"):
            lignes.append(f"<dt>Heures d'ouverture</dt><dd>{ech(e['heures'])}</dd>")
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
        # Bouton de réclamation seulement sur les fiches non réclamées :
        # dans le classeur, « Vérifié = oui » marque les fiches déjà
        # réclamées/validées (aucun autre champ de réclamation).
        bouton_reclamer = "" if e["verifie"] else (
            f'<a class="reclamer-bouton" href="/compte.html?fiche={ech(e["fiche_id"])}">'
            "C'est la fiche de votre entreprise ? Réclamez-la</a>\n")
        # Agent immobilier vérifié pionnier : miniatures de ses
        # propriétés à vendre en bas de sa fiche (Frédéric, 2027-01-01).
        bloc_proprietes = ""
        if e["verifie"] and e.get("pionnier") and e["categorie"] == "IMMOBILIER":
            ses = [a for a in vendre
                   if a["fiche_agent"] == e["fiche_id"] or a["agent"] == e["nom"]]
            if ses:
                bloc_proprietes = (
                    f'<h2>Ses propriétés à vendre ({len(ses)})</h2>'
                    f'<div class="grille">{"".join(carte_annonce(a) for a in ses)}</div>')
        autres_photos = (e.get("photos") or [])[1:]
        galerie = ("<div class=\"galerie\">" + "".join(
            f'<img src="{ech(u)}" alt="{ech(e["nom"])}" loading="lazy">'
            for u in autres_photos) + "</div>") if autres_photos else ""
        contenu = f"""<p><a href="/repertoire.html">← Répertoire</a> · <a href="/categories/{cat_slug[e['categorie']]}.html">{ech(e['categorie'])}</a></p>
<div class="fiche">
<span class="cat">{ech(e['categorie'])}</span>
<h1>{ech(e['nom'])}{verifie}{pionnier}</h1>
{img}{desc}
<dl>{''.join(lignes)}</dl>
<div class="actions">{liens_entreprise(e)}</div>
{bouton_reclamer}{galerie}{bloc_proprietes}
</div>"""
        ecrire(f"entreprises/{e['slug']}.html",
              page(titre, meta, contenu, og_image=e["image"], json_ld=ld_fiche))

    # ---------------------------------------------------------- pages catégorie
    for c in categories:
        items = [e for e in entreprises if e["categorie"] == c]
        items.sort(key=lambda e: (not a_photo(e), not e["pionnier"], not e["verifie"], e["ville"], e["nom"]))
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
        items.sort(key=lambda e: (not a_photo(e), not e["pionnier"], not e["verifie"], e["categorie"], e["nom"]))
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
        "m": mots_cles(e["categorie"], e["nom"], e["note"], e["site"]),
        "note": e["note"], "img": e["image"], "vf": e["verifie"], "pn": e["pionnier"], "ph": a_photo(e),
    } for e in entreprises]
    donnees_json = json.dumps(donnees, ensure_ascii=False)
    contenu = f"""<h1>Répertoire des francophones</h1>
<p class="sous-titre">{len(entreprises)} entreprises et services où l'on vous accueille en français.</p>
<div class="filtres recherche-repertoire">
<input type="search" id="q" placeholder="Rechercher un commerce, un service…" aria-label="Rechercher">
<select id="vil" aria-label="Ville"><option value="">Toutes les villes</option>{opts_vil}</select>
</div>
<div class="cats-boutons" id="cats">{boutons_cat}</div>
<p class="compteur" id="compteur"></p>
<div class="info-ville" id="info-ville" hidden></div>
<div class="grille" id="resultats"></div>
<h2 id="titre-elargie" hidden></h2>
<div class="grille" id="resultats-elargis"></div>
<h2>Parcourir par catégorie</h2>
<div class="pilules">{''.join(f'<a href="/categories/{cat_slug[c]}.html">{ech(c)}</a>' for c in categories)}</div>
<h2>Parcourir par ville</h2>
<div class="pilules">{''.join(f'<a href="/villes/{vil_slug[v]}.html">{ech(v)}</a>' for v in villes)}</div>
<script>
var DONNEES = {donnees_json};
var q=document.getElementById('q'), catSel='',
    vil=document.getElementById('vil'), res=document.getElementById('resultats'),
    cpt=document.getElementById('compteur'),
    infoVille=document.getElementById('info-ville'),
    titreElargie=document.getElementById('titre-elargie'),
    resElargis=document.getElementById('resultats-elargis');
function esc(s){{return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
function ini(n){{var m=String(n||'').split(/\s+/).filter(function(w){{return /^[A-Za-zÀ-ÿ]/.test(w);}});return ((m[0]?m[0][0]:'F')+(m[1]?m[1][0]:'')).toUpperCase();}}
function norm(s){{return String(s||'').toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g,'');}}
function mots(s){{return norm(s).split(/[^a-z0-9]+/).filter(function(w){{return w.length>0;}});}}
// Correspondance par préfixe (idée de Frédéric, 2026-12-26) : les 4-5
// premières lettres du mot tapé suffisent. « restaurant », « restaurent »
// et « restauran » rejoignent RESTAURATION ; « coiffeur », « coiffeuse »
// et « coiffure » se rejoignent. Score : exact 3, préfixe 5 lettres 2,
// préfixe 4 lettres 1, sinon 0.
function scoreMot(tape, mot){{
  if(tape===mot) return 3;
  if(tape.length>=3 && mot.indexOf(tape)===0) return 2;
  if(mot.length>=4 && tape.indexOf(mot)===0) return 2;
  var n=0; while(n<tape.length && n<mot.length && tape[n]===mot[n]) n++;
  if(n>=5) return 2;
  if(n>=4 && tape.length>=4 && mot.length>=4) return 1;
  return 0;
}}
function scoresFiche(e, tapes){{
  var forts=mots(e.n+' '+e.c+' '+(e.m||'')+' '+e.v);
  var faibles=mots(e.note||'');
  var noms=mots(e.n);
  return tapes.map(function(tape){{
    var meilleur=0;
    forts.forEach(function(mot){{var s=scoreMot(tape,mot); if(s>meilleur)meilleur=s;}});
    faibles.forEach(function(mot){{
      // Description : mot exact 2 points, préfixe 1 point seulement,
      // pour ne pas battre une correspondance de catégorie
      // (« assurance maison »).
      var s=mot===tape?2:(scoreMot(tape,mot)>0?1:0);
      if(s>meilleur)meilleur=s;
    }});
    // Mot exact dans le nom ou la description : la fiche précise
    // passe avant sa catégorie (« plombier » : Acer Plumbing d'abord).
    if(meilleur>0 && (noms.indexOf(tape)>=0 || faibles.indexOf(tape)>=0))
      meilleur+=1;
    return meilleur;
  }});
}}
// Même recherche, avec ou sans la ville : sert aux résultats dans la
// ville choisie et à la recherche élargie (partout), pour que les deux
// nombres soient calculés exactement de la même façon.
function chercher(villeChoisie){{
  var tapes=mots(q.value);
  var liste=[];
  DONNEES.forEach(function(e){{
    if(catSel && e.c!==catSel) return;
    if(villeChoisie && e.v!==villeChoisie) return;
    if(!tapes.length){{liste.push({{e:e,total:0,trouves:0,scores:[]}}); return;}}
    var scores=scoresFiche(e,tapes);
    if(scores.some(function(s){{return s>0;}}))
      liste.push({{e:e,total:0,trouves:0,scores:scores}});
  }});
  // Un préfixe de 4 lettres (score 1) ne compte que si aucun mot tapé
  // ne trouve mieux ailleurs : « renofix » ne doit pas sortir toutes
  // les fiches « rénovation », mais « hallendale » doit trouver
  // Hallandale.
  tapes.forEach(function(tape,i){{
    var max=0;
    liste.forEach(function(x){{if(x.scores[i]>max)max=x.scores[i];}});
    if(max>=2) liste.forEach(function(x){{if(x.scores[i]===1)x.scores[i]=0;}});
  }});
  liste=liste.filter(function(x){{
    if(!tapes.length) return true;
    x.trouves=x.scores.filter(function(s){{return s>0;}}).length;
    // Le premier mot tapé pèse double (« assurance maison » :
    // les assurances avant les maisons).
    x.total=x.scores.reduce(function(a,s,i){{return a+s*(i===0?2:1);}},0);
    return x.trouves>0;
  }});
  // Si des fiches correspondent à tous les mots tapés au moins aussi
  // bien que les partielles, on ne garde qu'elles ; sinon on montre
  // tout, classé par score.
  if(tapes.length>1){{
    var completes=liste.filter(function(x){{return x.trouves===tapes.length;}});
    var partielles=liste.filter(function(x){{return x.trouves<tapes.length;}});
    if(completes.length && partielles.length){{
      var mc=Math.max.apply(null,completes.map(function(x){{return x.total;}}));
      var mp=Math.max.apply(null,partielles.map(function(x){{return x.total;}}));
      if(mc>=mp) liste=completes;
    }} else if(completes.length) liste=completes;
  }}
  liste.sort(function(a,b){{
    if(b.total!==a.total) return b.total-a.total;
    if(b.trouves!==a.trouves) return b.trouves-a.trouves;
    var d=(b.e.ph?1:0)-(a.e.ph?1:0); if(d!==0) return d;
    d=(b.e.pn?1:0)-(a.e.pn?1:0); if(d!==0) return d;
    return (b.e.vf?1:0)-(a.e.vf?1:0);
  }});
  return liste.map(function(x){{return x.e;}});
}}
function carteHTML(e){{
  return '<a class="carte" href="/entreprises/'+e.s+'.html">'
    +(e.img?'<img src="'+esc(e.img)+'" alt="" loading="lazy">':'<span class="sans-photo">'+ini(e.n)+'</span>')
    +'<span class="cat">'+esc(e.c)+'</span>'
    +'<h3>'+esc(e.n)+(e.vf?' <span class="badge verifie">✓ Vérifié</span>':'')+(e.pn?' <span class="badge pionnier"><img src="/badge-pionnier.png" alt="">Pionnier</span>':'')+'</h3>'
    +'<p class="ville">'+esc(e.v)+'</p>'
    +(e.note?'<p class="note">'+esc(e.note)+'</p>':'')+'</a>';
}}
function nbResultats(n){{return n+(n>1?' résultats':' résultat');}}
function filtrer(){{
  var liste=chercher(vil.value);
  cpt.textContent=liste.length+' résultat(s)';
  res.innerHTML=liste.map(carteHTML).join('');
  // Ville choisie (recherche de l'accueil Quoi ? / Où ?, ou filtre du
  // répertoire) : toujours dire combien de résultats dans cette ville,
  // même 0 et même s'il y en a quelques-uns, et toujours offrir la
  // recherche élargie partout (demande de Frédéric, 2026-12-29).
  // À 0 dans la ville, les résultats de partout s'affichent tout de
  // suite en dessous ; sinon, le bouton « Voir partout » les montre.
  if(!vil.value){{
    infoVille.hidden=true; infoVille.innerHTML='';
    titreElargie.hidden=true; resElargis.innerHTML='';
    return;
  }}
  var partout=chercher('');
  infoVille.hidden=false;
  infoVille.innerHTML='<p>'+nbResultats(liste.length)+' dans cette ville ('+esc(vil.value)+')</p>'
    +'<button type="button" class="btn" id="voir-partout">Recherche élargie : voir partout ('+nbResultats(partout.length)+')</button>';
  document.getElementById('voir-partout').addEventListener('click',function(){{
    vil.value=''; filtrer();
  }});
  if(liste.length===0 && partout.length>0){{
    titreElargie.hidden=false;
    titreElargie.textContent='Recherche élargie — '+nbResultats(partout.length)+' partout';
    resElargis.innerHTML=partout.map(carteHTML).join('');
  }} else {{
    titreElargie.hidden=true; resElargis.innerHTML='';
  }}
}}
// Comptage des recherches (corrigé le 2026-12-26) : on ne compte que le
// terme FINAL, une seule fois, quand la personne a fini : Entrée, sortie
// du champ, clic sur un résultat ou départ de la page. Avant, un délai
// de 1,2 s comptait chaque pause en cours de frappe (« res », « rest »…),
// ce qui gonflait le nombre de recherches et de « sans résultat ».
// La recherche elle-même reste instantanée à l'écran.
var dernierTermeMesure='', zoneRecherche='repertoire';
function mesurerRecherche(){{
  var t=q.value.trim(); if(t.length<3)return;
  var cle=t.toLowerCase();
  if(cle===dernierTermeMesure)return; dernierTermeMesure=cle;
  var nb=res.children.length;
  if(window.fpMesurerRecherche)window.fpMesurerRecherche(t,nb,zoneRecherche);
  else{{window.__fpFileRecherches=window.__fpFileRecherches||[];
    window.__fpFileRecherches.push({{search_term:t.slice(0,100),nombre_resultats:nb,zone_recherche:zoneRecherche}});}}
  zoneRecherche='repertoire';
}}
[q,vil].forEach(function(el){{el.addEventListener('input',filtrer);}});
q.addEventListener('keydown',function(ev){{if(ev.key==='Enter')mesurerRecherche();}});
q.addEventListener('blur',mesurerRecherche);
res.addEventListener('click',mesurerRecherche,true);
window.addEventListener('pagehide',mesurerRecherche);
document.querySelectorAll('#cats button').forEach(function(b){{b.addEventListener('click',function(){{
  document.querySelectorAll('#cats button').forEach(function(x){{x.classList.remove('actif');}});
  b.classList.add('actif'); catSel=b.getAttribute('data-cat'); filtrer();
  if(catSel&&window.fpMesurerCategorie)window.fpMesurerCategorie(catSel);
}});}});
// Catégories triées par les visites d'hier (demande Frédéric,
// 2027-01-01) : « Toutes » en premier, puis les plus visitées hier,
// égalités et sans visite en ordre alphabétique. Si le compteur ne
// répond pas, l'ordre alphabétique de la page reste tel quel.
fetch('https://compteur-francophare.fredwalt.workers.dev/categories-hier')
.then(function(r){{return r.ok?r.json():null;}})
.then(function(d){{
  if(!d||!d.scores)return;
  var boite=document.getElementById('cats'); if(!boite)return;
  var boutons=[].slice.call(boite.querySelectorAll('button'));
  boutons.sort(function(a,b){{
    var ca=a.getAttribute('data-cat'),cb=b.getAttribute('data-cat');
    if(!ca)return -1; if(!cb)return 1;
    var sa=d.scores[ca]||0,sb=d.scores[cb]||0;
    if(sb!==sa)return sb-sa;
    return ca.localeCompare(cb,'fr');
  }});
  boutons.forEach(function(b){{boite.appendChild(b);}});
}}).catch(function(){{}});
var params=new URLSearchParams(location.search);
var q0=params.get('q'); if(q0) q.value=q0;
var v0=params.get('v'); if(v0) vil.value=v0;
var c0=params.get('cat');
if(c0){{ catSel=c0; document.querySelectorAll('#cats button').forEach(function(x){{ x.classList.toggle('actif', x.getAttribute('data-cat')===c0); }}); }}
if(params.get('src')==='accueil')zoneRecherche='accueil';
filtrer();
// Arrivée depuis l'accueil avec un terme : compté une fois, au départ
// de la page, au clic sur un résultat ou à la sortie du champ.
</script>"""
    ecrire("repertoire.html", page(
        "Répertoire des francophones | FrancoPhare",
        f"Répertoire de {len(entreprises)} commerces et services francophones : restauration, santé, immobilier, construction et plus. FrancoPhare, le guide des francophones.",
        contenu, actif="repertoire"))

    # ---------------------------------------------------------- carte
    # vérifiées en dernier : dessinées à l'avant sur la carte
    points = [{"n": e["nom"], "c": e["categorie"], "v": e["ville"],
               "s": e["slug"], "lat": float(e["lat"]), "lng": float(e["lng"]),
               "vf": e["verifie"]}
              for e in sorted(geo, key=lambda e: e["verifie"])]
    centres_villes = {}
    for e in geo:
        if e["ville"] and e["ville"] not in centres_villes:
            centres_villes[e["ville"]] = [float(e["lat"]), float(e["lng"])]
    opts_vil_carte = "".join(
        f'<option value="{ech(v)}">{ech(v)}</option>' for v in sorted(centres_villes))
    contenu = f"""<h1>Carte des commerces francophones</h1>
<p class="sous-titre">{len(points)} entreprises géolocalisées. Touchez une épingle pour voir la fiche.</p>
<div class="filtres">
<select id="ville-centre" aria-label="Ville de départ"><option value="">Toutes les villes</option>{opts_vil_carte}</select>
<select id="rayon" aria-label="Rayon"><option value="0">Sans limite de rayon</option><option value="10">10 km</option><option value="25">25 km</option><option value="50">50 km</option><option value="100">100 km</option></select>
<button class="btn" id="geo" type="button">Autour de moi</button>
</div>
<p class="compteur" id="compteur-carte"></p>
<div class="legende-carte"><span><i class="pastille verifiee"></i>Entreprise vérifiée</span><span><i class="pastille autre"></i>Autre entreprise</span></div>
<div id="carte"></div>
<link rel="stylesheet" href="vendor/leaflet/leaflet.css">
<script src="vendor/leaflet/leaflet.js"></script>
<script>
var POINTS = {json.dumps(points, ensure_ascii=False)};
var VILLES = {json.dumps(centres_villes, ensure_ascii=False)};
var plan = L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{maxZoom: 18, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}});
var satellite = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}', {{maxZoom: 18, attribution: 'Tiles &copy; Esri &mdash; Source: Esri, i-cubed, USDA, USGS, AEX, GeoEye, Getmapping, Aerogrid, IGN, IGP, UPR-EGP, and the GIS User Community'}});
var carte = L.map('carte', {{layers: [plan]}}).setView([26.1, -80.15], 9);
L.control.layers({{'Plan': plan, 'Satellite': satellite}}, null, {{collapsed: false}}).addTo(carte);
var iconeVerifiee = L.divIcon({{className: '', html: '<div class="epingle verifiee"></div>', iconSize: [26, 26], iconAnchor: [13, 26], popupAnchor: [0, -24]}});
var iconeAutre = L.divIcon({{className: '', html: '<div class="epingle autre"></div>', iconSize: [26, 26], iconAnchor: [13, 26], popupAnchor: [0, -24]}});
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
    L.marker([p.lat, p.lng], {{icon: p.vf ? iconeVerifiee : iconeAutre,
      zIndexOffset: p.vf ? 1000 : 0}}).addTo(groupe).bindPopup(
      '<strong>'+p.n+'</strong>'
      +(p.vf ? ' <span class="badge verifie">✓ Vérifié</span>' : '')
      +'<br>'+p.c+' · '+p.v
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
    # Événements multi-jours en cours (règle Frédéric, 2026-12-16,
    # rappelée le 2027-01-01) : la date affichée commence toujours
    # aujourd'hui et avance chaque jour, les jours passés disparaissent
    # (Baymingo 1er déc.-4 janv. : le 1er janvier, « 1er janvier au
    # 4 janvier »). Tri : à venir d'abord, en cours après.
    for e in evenements:
        e["debut_affiche"] = max(e["debut"], TODAY)
        e["en_cours"] = e["debut"] <= TODAY
    evenements.sort(key=lambda e: (
        e["en_cours"],
        e["fin"] if e["en_cours"] else e["debut"],
        e["nom"]))
    def label_evenement(e):
        d = date_fr(e["debut_affiche"].strftime("%d/%m/%Y"))
        if e["fin"] != e["debut_affiche"]:
            d += " au " + date_fr(e["fin"].strftime("%d/%m/%Y"))
        return d
    blocs = []
    for e in evenements:
        d = label_evenement(e)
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
    # Deux gros boutons en haut : cliquer inverse la priorité des
    # sections, sans scroller (demande de Frédéric, 2027-01-01).
    contenu = f"""<h1>Immobilier</h1>
<p class="sous-titre">Annonces de la communauté francophone : à vendre et à louer.</p>
<div class="bascule-immobilier">
<button type="button" id="btn-vendre" class="actif">🏠 À vendre ({len(vendre)})</button>
<button type="button" id="btn-louer">🔑 À louer ({len(louer)})</button>
</div>
<div id="sections-immobilier">
<section id="section-vendre">
<div class="titre-section"><h2>À vendre ({len(vendre)})</h2><a class="btn" href="/compte.html?proposer=bien&amp;type=vendre">🏠 Mettre votre propriété à vendre</a></div>
<div class="grille">{''.join(carte_annonce(a) for a in vendre)}</div>
</section>
<section id="section-louer">
<div class="titre-section"><h2>À louer ({len(louer)})</h2><a class="btn" href="/compte.html?proposer=bien&amp;type=louer">🏠 Mettre votre propriété à louer</a></div>
<div class="grille">{''.join(carte_annonce(a) for a in louer)}</div>
</section>
</div>
<script>
(function(){{
  var boite=document.getElementById('sections-immobilier');
  var sv=document.getElementById('section-vendre');
  var sl=document.getElementById('section-louer');
  var bv=document.getElementById('btn-vendre');
  var bl=document.getElementById('btn-louer');
  function priorite(premiere){{
    if(premiere==='louer'){{boite.appendChild(sv);boite.insertBefore(sl,sv);}}
    else{{boite.appendChild(sl);boite.insertBefore(sv,sl);}}
    bv.classList.toggle('actif',premiere==='vendre');
    bl.classList.toggle('actif',premiere==='louer');
  }}
  bv.addEventListener('click',function(){{priorite('vendre');}});
  bl.addEventListener('click',function(){{priorite('louer');}});
}})();
</script>"""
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
        if hero and (bandeau(a) or badges_annonce(a)):
            hero = f'<span class="photo-bandeau">{hero}{badges_annonce(a)}{bandeau(a)}</span>'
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
        "label": label_evenement(e),
    } for e in evenements], ensure_ascii=False)
    # Tuile Météo retirée de Parcourir le 2026-12-25 ; ligne météo du hero gardée.
    url_meteo_fll = ("https://api.open-meteo.com/v1/forecast?latitude=26.1224&longitude=-80.1373"
                     "&current=temperature_2m,weather_code"
                     "&daily=temperature_2m_max,temperature_2m_min"
                     "&timezone=America%2FNew_York&forecast_days=1")
    # Bandeau pionnières : toutes les fiches Pionnier du classeur, sans ville
    # (retirée le 2027-01-01 sur le mot de Frédéric : Saint-Sauveur ne marche pas),
    # vraies photos d'abord, piste doublée pour la boucle sans coupure.
    pionnieres = sorted((e for e in entreprises if e.get("pionnier")),
                        key=lambda e: (not a_photo(e), e["nom"]))
    def mini_pionniere(e, copie=False):
        vis = (f'<img class="photo" src="{ech(e["image"])}" alt="" loading="lazy">'
               if a_photo(e) else
               f'<span class="sans-photo">{ech(initiales(e["nom"]))}</span>')
        aria = ' aria-hidden="true" tabindex="-1"' if copie else ""
        return (f'<a class="mini-pionniere" href="/entreprises/{e["slug"]}.html"{aria}>{vis}'
                f'<img class="logo-pionnier" src="/badge-pionnier.png" alt="Pionnier">'
                f'<span class="nom">{ech(e["nom"])}</span></a>')
    piste_pionnieres = "".join(mini_pionniere(e) for e in pionnieres)
    piste_pionnieres += "".join(mini_pionniere(e, copie=True) for e in pionnieres)
    bandeau_pionnieres = (
        f'<h2>Merci à nos entreprises pionnières</h2>'
        f'<div class="bandeau-pionnieres"><div class="piste">{piste_pionnieres}</div></div>'
        if pionnieres else "")
    opts_vil_hero = "".join(f'<option value="{ech(v)}">{ech(v)}</option>' for v in villes)
    nb_epingles = len(points)
    contenu = f"""<div class="hero-photo">
<img src="/photo-plage.jpg" alt="La plage vue du ciel : le sable blanc et l'océan turquoise">
<div class="hero-texte">
<h1>Commerces et services francophones en Floride</h1>
<p class="sous">{len(entreprises)} commerces et services où l'on vous accueille en français, autour de vous.</p>
<form class="filtres recherche-repertoire hero-recherche" action="/repertoire.html" method="get">
<input type="hidden" name="src" value="accueil">
<input type="search" name="q" placeholder="Rechercher un commerce, un service…" aria-label="Rechercher">
<select name="v" aria-label="Ville"><option value="">Toutes les villes</option>{opts_vil_hero}</select>
<button class="btn" type="submit">Rechercher</button>
</form>
<p class="meteo-ligne" id="meteo-accueil"></p>
</div>
</div>
<h2>Parcourir</h2>
<div class="grille-principale">
<a class="tuile-principale repertoire" href="/repertoire.html"><span class="ic">💼</span><span class="lb">Répertoire</span><span class="st">{len(entreprises)} commerces et services en français</span></a>
<a class="tuile-principale carte-tuile" href="/carte.html"><span class="ic">🗺️</span><span class="lb">Carte</span><span class="st">{nb_epingles} entreprises épinglées près de vous</span></a>
</div>
<div class="grille-app">
<a class="tuile-app" href="/evenements.html"><span class="ic">🎟️</span><span class="lb">Événements</span></a>
<a class="tuile-app" href="/transport.html"><span class="ic">🚗</span><span class="lb">Transport</span></a>
<a class="tuile-app" href="/immobilier.html"><span class="ic">🏠</span><span class="lb">Immobilier</span></a>
<a class="tuile-app" href="/groupes.html"><span class="ic">👥</span><span class="lb">Groupes</span></a>
<a class="tuile-app" href="/journaux.html"><span class="ic">📰</span><span class="lb">Journaux</span></a>
</div>
<p class="liens-discrets">Aussi sur <a href="{APPSTORE_URL}" rel="noopener" target="_blank">App Store</a> · <a href="{PLAY_URL}" rel="noopener" target="_blank">Google Play</a> · <a href="{FB_URL}">Facebook</a> — même compte que sur le site.</p>
{bandeau_pionnieres}
<h2>Prochains événements</h2>
<div class="defile" id="prochains"></div>
<p><a href="/evenements.html">Tous les événements →</a></p>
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
         "Créez votre compte sur francophare.com ou dans l'application FrancoPhare, c'est le même compte. Pour réclamer votre fiche, ouvrez-la sur le site ou dans l'application et touchez « Réclamer cette fiche » : si votre compte entreprise est validé, votre fiche gardée et vos coordonnées correspondent à la fiche, aucun code supplémentaire n'est demandé; sinon, un code de confirmation de 6 chiffres est envoyé par texto ou par courriel aux coordonnées inscrites sur la fiche. Une fois la fiche liée à votre compte, vous pouvez corriger vos coordonnées et ajouter vos photos, sur le site comme dans l'application.",
         '<a href="/compte.html">Mon compte FrancoPhare</a> · <a href="/repertoire.html">Le répertoire</a>'),
        ("Mon commerce n'est pas dans le répertoire. Comment l'ajouter ?",
         f"Créez votre compte gratuit sur francophare.com ou dans l'application, c'est le même compte, puis proposez votre entreprise, un événement, un bien immobilier ou un transport de véhicule depuis votre compte. Vous pouvez aussi nous écrire à {CONTACT}. L'ajout est gratuit, et notre équipe vérifie chaque proposition avant publication.",
         '<a href="/compte.html">Mon compte FrancoPhare</a>'),
        ("Comment corriger ou retirer une fiche ?",
         f"Si vous avez réclamé votre fiche, vous pouvez la modifier directement sur le site ou dans l'application. Sinon, écrivez-nous à {CONTACT} : nous corrigeons la fiche, et nous la retirons sur simple demande, sans discussion.",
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
