#!/usr/bin/env python3
"""Génère les maquettes HTML d'E0 (cinq écrans + index) dans docs/design/maquettes/.

Les pages sont produites à partir de trois sources, jamais recopiées à la main :
  - web/src/design/tokens.css          (jetons, GÉNÉRÉ depuis docs/design/tokens.json) ;
  - docs/design/maquettes/composants.css (feuille de composants, uniquement des var(--...)) ;
  - les gabarits de ce script (structure et textes d'exemple du cahier v1.1, p. 13 à 15).

Chaque page est AUTONOME : CSS dans la page, polices et logos en data URI, aucune ressource
externe (ouvrable par double-clic, hors ligne). La sortie est déterministe (aucune date, aucun hasard).

Usage (depuis la racine du dépôt) :
  python scripts/build_mockups.py            # écrit les pages
  python scripts/build_mockups.py --check    # échoue si une page n'est pas à jour
Bibliothèque standard seule ; compatible Python 3.11.
"""

from __future__ import annotations

import argparse
import base64
import re
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
TOKENS_CSS = RACINE / "web" / "src" / "design" / "tokens.css"
POLICES = RACINE / "web" / "src" / "design" / "fonts"
LOGOS = RACINE / "docs" / "design" / "assets"
DOSSIER = RACINE / "docs" / "design" / "maquettes"
COMPOSANTS_CSS = DOSSIER / "composants.css"

NB = "\u00a0"  # espace insécable : séparateur de milliers (glyphe garanti dans Inter)
DATE_DOC = "1er décembre 2026"

# --------------------------------------------------------------------------- icônes
_ICONES: dict[str, str] = {
    "tableau": '<rect x="2" y="2" width="5" height="5" rx="1.5"/><rect x="9" y="2" width="5" height="5" rx="1.5"/>'
    '<rect x="2" y="9" width="5" height="5" rx="1.5"/><rect x="9" y="9" width="5" height="5" rx="1.5"/>',
    "ventes": '<rect x="2.5" y="4" width="11" height="9.5" rx="2.2"/><path d="M5.5 2.5v3M10.5 2.5v3"/>',
    "achats": '<path d="M2 3h2l1.5 7h6.5l1.2-5H5"/><circle cx="6.5" cy="12.8" r=".9"/><circle cx="11.5" cy="12.8" r=".9"/>',
    "stock": '<rect x="2.5" y="3" width="11" height="10" rx="2.2"/><path d="M2.5 7h11"/>',
    "compta": '<rect x="3" y="2.5" width="10" height="11" rx="2.2"/><path d="M6 2.5v11"/>',
    "rapports": '<path d="M3 13V8M6.5 13V4M10 13V9M13.5 13V6"/>',
    "parametres": '<circle cx="8" cy="8" r="5.5"/><circle cx="8" cy="8" r="1.8"/>',
    "aide": '<circle cx="8" cy="8" r="5.5"/><path d="M6.4 6.4a1.7 1.7 0 1 1 2.4 1.5c-.5.3-.8.7-.8 1.3M8 11.3v.1"/>',
    "deconnexion": '<path d="M6.5 3H4.5A1.5 1.5 0 0 0 3 4.5v7A1.5 1.5 0 0 0 4.5 13h2M9 5.5 11.5 8 9 10.5M11.5 8H6"/>',
    "recherche": '<circle cx="7" cy="7" r="4.2"/><path d="m10.3 10.3 3 3"/>',
    "cloche": '<path d="M4 11V7.5a4 4 0 0 1 8 0V11l1 1.5H3zM6.5 14h3"/>',
    "filtre-entonnoir": '<path d="M2.5 3.5h11L9.5 8.5v4l-3 1v-5z"/>',
    "crayon": '<path d="M4 12 12 4"/>',
}
_TRIANGLES = {
    "chevron": "M3 5h10l-5 6z",
    "haut": "M8 3 13.5 12h-11z",
    "bas": "M8 13 2.5 4h11z",
}


def icone(nom: str) -> str:
    if nom in _TRIANGLES:
        return (
            '<svg class="ico" viewBox="0 0 16 16" aria-hidden="true" focusable="false">'
            f'<path d="{_TRIANGLES[nom]}" fill="currentColor" stroke="none"/></svg>'
        )
    return (
        '<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" aria-hidden="true" '
        f'focusable="false">{_ICONES[nom]}</svg>'
    )


# --------------------------------------------------------------------------- ressources
def _data_uri(chemin: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(chemin.read_bytes()).decode("ascii")


def css_jetons() -> str:
    """tokens.css avec les polices converties en data URI (page autonome)."""
    brut = TOKENS_CSS.read_text(encoding="utf-8")

    def remplacer(m: re.Match[str]) -> str:
        return f'url("{_data_uri(POLICES / m.group(1), "font/woff2")}")'

    return re.sub(r'url\("\./fonts/([^"]+\.woff2)"\)', remplacer, brut)


def logo(nom: str) -> str:
    return _data_uri(LOGOS / f"{nom}.png", "image/png")


# --------------------------------------------------------------------------- briques HTML
def rp(n: int, html: str, cls: str = "") -> str:
    """Enveloppe un élément et pose un repère numéroté à son coin supérieur droit."""
    return f'<span class="rp {cls}">{html}<span class="repere repere-bord" aria-hidden="true">{n}</span></span>'


def item_nav(libelle: str, ico: str, actif: bool = False, parent: bool = False, href: str = "#") -> str:
    courant = ' aria-current="page"' if actif else ""
    classe = "nav-item parent" if parent else "nav-item"
    sortie = icone(ico) if ico else ""
    return f'<li><a class="{classe}" href="{href}"{courant}>{sortie}<span>{libelle}</span></a></li>'


def barre_laterale(actif: str, ventes_ouvert: bool = False, reperes: bool = False) -> str:
    """Barre latérale pilotée par le catalogue (une entrée par module actif)."""
    entrees = [
        ("tableau-de-bord", "Tableau de bord", "tableau"),
        ("ventes", "Ventes", "ventes"),
        ("achats", "Achats", "achats"),
        ("stock", "Stock", "stock"),
        ("comptabilite", "Comptabilité", "compta"),
        ("rapports", "Rapports", "rapports"),
    ]
    items = []
    for cle, libelle, ico in entrees:
        if cle == "ventes" and ventes_ouvert:
            sous = [("Clients", False), ("Devis", False), ("Commandes", False), ("Factures", True), ("Paiements", False), ("Impayés", False)]
            liste = "".join(item_nav(nom, "", a) for nom, a in sous)
            items.append(item_nav(libelle, ico, parent=True) + f'<li><ul class="nav-sous" aria-label="Ventes">{liste}</ul></li>')
        else:
            items.append(item_nav(libelle, ico, actif=(cle == actif)))
    nav = f'<ul class="nav">{"".join(items)}</ul>'
    carte = (
        '<div class="carte-accent carte-abonnement"><p class="t-titre-carte">Abonnement</p>'
        '<p class="t-legende">Actif jusqu&rsquo;au 30 juin 2027</p>'
        '<button class="btn btn-selection" type="button" style="margin-top: var(--space-2); width: 100%;">Gérer</button></div>'
    )
    if reperes:
        nav = rp(1, nav).replace('class="rp"', 'class="rp rp-bloc"')
        carte = rp(7, carte).replace('class="rp"', 'class="rp rp-bloc"')
    pied = (
        '<ul class="nav pied-nav">'
        + item_nav("Paramètres", "parametres")
        + item_nav("Aide", "aide")
        + item_nav("Déconnexion", "deconnexion")
        + "</ul>"
    )
    marque = (
        f'<div class="marque"><img src="{logo("logo-noir-va")}" alt="Vorpal"/>'
        '<span class="gras t-tableau">Business Manager</span></div>'
    )
    return (
        f'<aside class="barre-laterale" aria-label="Navigation principale">{marque}'
        f'<nav>{nav}</nav><div class="espace"></div>{carte}{pied}</aside>'
    )


def controles_haut(sync: str, reperes: bool = False) -> str:
    """Sélecteur d'entreprise, recherche, état de synchronisation, notifications, profil."""
    selecteur = (
        '<button class="selecteur" type="button" aria-haspopup="listbox" aria-label="Entreprise : SARL Exemple">'
        f'<span class="gauche"><span class="point"></span>SARL Exemple</span>{icone("chevron")}</button>'
    )
    recherche = (
        '<label class="champ" style="width: 219px;">' + icone("recherche")
        + '<input type="search" placeholder="Rechercher&hellip;" aria-label="Recherche globale"/></label>'
    )
    if sync == "en-ligne":
        etat = '<span class="pilule-etat-sync en-ligne" role="status"><span class="point"></span>En ligne &middot; à jour</span>'
    else:
        etat = '<span class="pilule-etat-sync" role="status">Hors ligne &middot; 3 en attente</span>'
    cloche = f'<button class="icone-bouton" type="button" aria-label="Notifications">{icone("cloche")}</button>'
    profil = '<button class="avatar" type="button" aria-label="Profil : SJ">SJ</button>'
    morceaux = [selecteur, recherche, etat, cloche, profil]
    if reperes:
        morceaux = [rp(i + 2, m) for i, m in enumerate(morceaux)]
    return f'<div class="rangee rangee-fin">{"".join(morceaux)}</div>'


def etat(nom: str) -> str:
    libelles = {"payee": "Payée", "emise": "Émise", "en-retard": "En retard", "brouillon": "Brouillon"}
    return f'<span class="etat etat-{nom}">{libelles[nom]}</span>'


def montant(valeur: str) -> str:
    """Espace insécable entre les groupes de milliers ; l'espace avant la devise reste normale."""
    return re.sub(r"(?<=\d) (?=\d{3})", NB, valeur)


# --------------------------------------------------------------------------- écrans
def ecran_coquille() -> str:
    """Écran 1 : la coquille seule, avec repères sur chaque élément de la barre latérale et de la barre supérieure."""
    haut = (
        '<div class="rangee" style="min-height: 40px;"><h1 class="t-h1">Titre de l&rsquo;écran</h1>'
        + controles_haut("en-ligne", reperes=True)
        + "</div>"
    )
    vide = (
        '<div class="zone-vide"><p class="t-h2">Zone de contenu de l&rsquo;écran</p>'
        '<p class="t-legende">Chaque module y affiche son écran : tableau de bord, listes, formulaires.</p></div>'
    )
    return (
        '<div class="ecran" data-theme="clair" lang="fr">'
        + barre_laterale("tableau-de-bord", reperes=True)
        + f'<main class="principal">{haut}{vide}</main></div>'
    )


def ecran_tableau_de_bord() -> str:
    filtres = (
        '<div class="rangee" role="group" aria-label="Période">'
        '<button class="filtre" type="button" aria-pressed="false">Jour</button>'
        '<button class="filtre" type="button" aria-pressed="false">Semaine</button>'
        '<button class="filtre" type="button" aria-pressed="true">Mois</button>'
        '<button class="filtre" type="button" aria-pressed="false">Année</button>'
        '<button class="filtre rangee-fin" type="button" style="width: 244px; justify-content: center;" aria-label="Plage de dates">'
        "1 nov. 2026 &ndash; 30 nov. 2026</button></div>"
    )

    def kpi(libelle: str, valeur: str, haut_bas: str, note: str, accent: bool = False) -> str:
        classe = "carte-accent kpi" if accent else "carte kpi"
        return (
            f'<article class="{classe}"><p class="t-legende">{libelle}</p><p class="t-h1">{valeur}</p>'
            f'<p class="t-legende variation">{icone(haut_bas)}<span>{note}</span></p></article>'
        )

    kpis = (
        '<section class="grille-4" aria-label="Indicateurs">'
        + kpi("Chiffre d&rsquo;affaires", montant("23 902,00 USD"), "haut", "+ 4,2 % vs octobre", accent=True)
        + kpi("Encaissements", montant("18 410,00 USD"), "haut", "+ 1,7 % vs octobre")
        + kpi("Créances ouvertes", montant("11 730,00 USD"), "bas", "&minus; 2,9 % vs octobre")
        + kpi("Articles sous le seuil", "12 articles", "haut", "3 de plus que la semaine passée")
        + "</section>"
    )

    mois = [("Juin", 56.8), ("Juil.", 67.2), ("Août", 86.0), ("Sept.", 51.2), ("Oct.", 78.4), ("Nov.", 95.6)]
    axe = "".join(f"<span>{v}</span>" for v in ["25K", "20K", "15K", "10K", "5K", "0"])
    lignes = "".join(f'<div class="graph-ligne" style="top: {p}%;"></div>' for p in (0, 20, 40, 60, 80))
    barres = []
    for nom, h in mois:
        if nom == "Nov.":
            barres.append(f'<div class="barre mise-en-avant" style="height: {h}%;"><span class="infobulle">23,9K</span></div>')
        else:
            barres.append(f'<div class="barre" style="height: {h}%;"></div>')
    etiquettes = "".join(
        f'<span class="{"actif" if nom == "Nov." else ""}">{nom}</span>' for nom, _ in mois
    )
    graphique = (
        '<section class="carte" aria-label="Chiffre d&rsquo;affaires par mois"><div class="tete-carte">'
        '<h2 class="t-titre-carte">Chiffre d&rsquo;affaires par mois (USD)</h2>'
        f'<button class="icone-bouton btn-doux" type="button" aria-label="Modifier le graphique">{icone("crayon")}</button></div>'
        f'<div class="graph" role="img" aria-label="Barres mensuelles de juin à novembre, novembre mis en avant : 23,9K"><div class="graph-axe t-legende">{axe}</div>'
        f'<div class="graph-zone">{lignes}<div class="graph-barres">{"".join(barres)}</div></div>'
        f'<div class="graph-mois">{etiquettes}</div></div></section>'
    )

    def tranche(libelle: str, valeur: str, largeur: float, secondaire: bool = False) -> str:
        classe = ' class="secondaire"' if secondaire else ""
        return (
            f'<div class="progres-ligne t-tableau"><span>{libelle}</span><span class="gras">{montant(valeur)}</span></div>'
            f'<div class="progres" role="presentation"><i{classe} style="width: {largeur}%;"></i></div>'
        )

    creances = (
        '<section class="carte" aria-label="Créances par ancienneté"><div class="tete-carte">'
        '<h2 class="t-titre-carte">Créances par ancienneté</h2><span class="t-legende">11' + NB + '730 USD</span></div>'
        + tranche("0 &ndash; 30 jours", "6 420,00", 100)
        + tranche("31 &ndash; 60 jours", "3 180,00", 49.5)
        + tranche("61 &ndash; 90 jours", "1 480,00", 23.1)
        + tranche("Plus de 90 jours", "650,00", 10.1, secondaire=True)
        + '<p class="t-legende" style="margin-top: var(--space-3);">Calculé à partir des agrégats réconciliés &middot; mis à jour à 06:00</p></section>'
    )

    lignes_f = [
        ("FA-2026-0412", "Société Kasaï Négoce", "24/11/2026", "USD", "1 240,00", "payee"),
        ("FA-2026-0411", "Établissements Mwamba", "23/11/2026", "CDF", "3 850 000,00", "emise"),
        ("FA-2026-0409", "Coopérative Lufira", "19/11/2026", "USD", "880,50", "en-retard"),
        ("Brouillon", "Épicerie Bakari", "26/11/2026", "USD", "215,00", "brouillon"),
    ]
    corps = "".join(
        f'<div class="tableau-ligne cols-recentes"><span class="gras">{n}</span><span>{c}</span><span>{d}</span><span>{dev}</span>'
        f'<span class="num">{montant(m)}</span><span>{etat(e)}</span></div>'
        for n, c, d, dev, m, e in lignes_f
    )
    dernieres = (
        '<section class="carte" aria-label="Dernières factures"><div class="tete-carte">'
        '<h2 class="t-titre-carte">Dernières factures</h2><a class="btn btn-doux" href="#">Voir tout</a></div>'
        '<div class="tableau" role="table" aria-label="Dernières factures" style="margin-top: var(--space-2);">'
        '<div class="tableau-ligne cols-recentes tableau-tete filet" role="row"><span>N°</span><span>Client</span><span>Date</span>'
        '<span>Devise</span><span class="num">Montant</span><span>Statut</span></div>'
        f'<div class="tableau-corps">{corps}</div></div></section>'
    )

    haut = (
        '<div class="rangee" style="min-height: 40px;"><h1 class="t-h1">Tableau de bord</h1>'
        + controles_haut("en-ligne")
        + "</div>"
    )
    return (
        '<div class="ecran" data-theme="clair" lang="fr">'
        + barre_laterale("tableau-de-bord")
        + f'<main class="principal">{haut}{filtres}{kpis}<div class="grille-2">{graphique}{creances}</div>{dernieres}</main></div>'
    )


def ecran_liste_factures() -> str:
    haut = (
        '<div class="rangee"><div><nav aria-label="Fil d&rsquo;Ariane" class="t-legende">Ventes &rsaquo; Factures</nav>'
        '<h1 class="t-h1">Factures</h1></div>' + controles_haut("hors-ligne") + "</div>"
    )
    actions = (
        '<div class="rangee">'
        '<button class="btn btn-plein" type="button" style="padding: 0 var(--space-8);">+ Nouvelle facture</button>'
        '<button class="btn" type="button" style="padding: 0 var(--space-8);">Importer Excel</button>'
        + rp(6, '<button class="btn" type="button" style="padding: 0 var(--space-8);">Exporter .xlsx</button>')
        + "</div>"
    )
    filtres = (
        '<div class="rangee"><label class="champ" style="width: 252px;">' + icone("recherche")
        + '<input type="search" placeholder="Client, numéro, montant&hellip;" aria-label="Rechercher une facture"/></label>'
        + "".join(
            f'<button class="filtre" type="button">{t}{icone("chevron")}</button>'
            for t in ("Statut : toutes", "Devise : USD &middot; CDF", "Période : novembre 2026", "Colonnes", "Vues")
        )
        + "</div>"
    )
    tete = (
        '<div class="tableau-ligne cols-factures tableau-tete dense" role="row">'
        '<input class="case" type="checkbox" aria-label="Tout sélectionner"/>'
        f'<span class="trie">N° {icone("haut")}</span>'
        + rp(1, f'<span class="trie" style="padding-right: var(--space-3);">Client {icone("filtre-entonnoir")}</span>')
        + f'<span class="trie">Date {icone("bas")}</span><span>Échéance</span><span>Dev.</span>'
        + rp(2, f'<span class="trie num" style="justify-content: flex-end; padding-right: var(--space-3);">{icone("bas")} Total</span>', "fin")
        + '<span class="num">Solde</span><span>Statut</span></div>'
    )
    donnees = [
        ("FA-2026-0412", "Société Kasaï Négoce", "24/11/26", "24/12/26", "USD", "1 240,00", "0,00", "payee"),
        ("FA-2026-0411", "Établissements Mwamba", "23/11/26", "23/12/26", "CDF", "3 850 000,00", "3 850 000,00", "emise"),
        ("FA-2026-0410", "Société Kasaï Négoce", "21/11/26", "21/12/26", "USD", "2 615,00", "2 615,00", "emise"),
        ("FA-2026-0409", "Coopérative Lufira", "19/11/26", "19/11/26", "USD", "880,50", "880,50", "en-retard"),
        ("FA-2026-0408", "Société Kasaï Négoce", "17/11/26", "17/12/26", "USD", "3 100,00", "0,00", "payee"),
        ("FA-2026-0407", "Transports Katanga", "14/11/26", "14/12/26", "CDF", "4 560 000,00", "0,00", "payee"),
        ("FA-2026-0406", "Coopérative Lufira", "12/11/26", "12/11/26", "USD", "1 004,00", "1 004,00", "en-retard"),
        ("FA-2026-0405", "Société Kasaï Négoce", "10/11/26", "10/12/26", "USD", "1 000,00", "0,00", "payee"),
        ("Brouillon", "Épicerie Bakari", "26/11/26", "&mdash;", "USD", "215,00", "215,00", "brouillon"),
    ]
    lignes = []
    for n, c, d, ech, dev, tot, sol, e in donnees:
        sel = n == "FA-2026-0410"
        edition = n == "FA-2026-0408"
        classe = "tableau-ligne cols-factures" + (" selectionnee" if sel else "")
        coche = f'<input class="case" type="checkbox" aria-label="Sélectionner {n}"' + (" checked" if sel else "") + "/>"
        cellule = (
            rp(3, '<span class="cellule-edition" style="min-width: 190px;">Société Kasaï Négo<span class="curseur"></span></span>')
            if edition
            else f"<span>{c}</span>"
        )
        lignes.append(
            f'<div class="{classe}" role="row">{coche}<span class="gras">{n}</span>{cellule}<span>{d}</span><span>{ech}</span>'
            f'<span>{dev}</span><span class="num">{montant(tot)}</span><span class="num" style="font-weight: 400;">{montant(sol)}</span><span>{etat(e)}</span></div>'
        )
    totaux = (
        '<div class="tableau-totaux">'
        '<div class="tableau-ligne cols-factures"><span></span>' + rp(4, '<span style="padding-right: var(--space-4);">Totaux USD (6 factures)</span>', "large") + '<span></span><span></span><span></span>'
        f'<span class="num">{montant("9 854,50")}</span><span class="num">{montant("4 714,50")}</span><span></span></div>'
        '<div class="tableau-ligne cols-factures"><span></span><span style="grid-column: 2 / 4; white-space: nowrap;">Totaux CDF (2 factures)</span><span></span><span></span><span></span>'
        f'<span class="num">{montant("8 410 000,00")}</span><span class="num">{montant("3 850 000,00")}</span><span></span></div></div>'
    )
    pied = (
        '<div class="pied-tableau">'
        + rp(5, '<span class="t-legende" style="padding-right: var(--space-5);">1 &ndash; 9 sur 1' + NB + '284 &middot; 1 ligne sélectionnée &middot; Ctrl + C copie vers Excel</span>')
        + '<nav class="pagination" aria-label="Pagination"><button class="page-btn" type="button">Préc.</button>'
        '<button class="page-btn" type="button" aria-current="page">1</button><button class="page-btn" type="button">2</button>'
        '<button class="page-btn" type="button">3</button><button class="page-btn" type="button">Suiv.</button></nav></div>'
    )
    carte = (
        '<section class="carte carte-tableau" aria-label="Liste des factures"><div class="tableau" role="table" aria-label="Factures">'
        f'{tete}<div class="tableau-corps zebre">{"".join(lignes)}</div>{totaux}</div>{pied}</section>'
    )
    return (
        '<div class="ecran" data-theme="clair" lang="fr">'
        + barre_laterale("ventes", ventes_ouvert=True)
        + f'<main class="principal">{haut}{actions}{filtres}{carte}</main></div>'
    )


TEXTES_CONNEXION = {
    "fr": {
        "lang": "fr", "titre": "Bienvenue", "carte": "Se connecter", "accroche": "Entrez dans votre zone de performance",
        "id": "Identifiant", "mdp": "Mot de passe", "confiance": "Rester connecté sur cet appareil de confiance",
        "bouton": "Se connecter",
        "oubli": "Mot de passe oublié ? Demandez un mot de passe temporaire à l&rsquo;administrateur de votre entreprise.",
        "hors": "Fonctionne hors ligne", "langue": "Langue",
    },
    "en": {
        "lang": "en", "titre": "Welcome", "carte": "Sign in", "accroche": "Step into your performance zone",
        "id": "Username", "mdp": "Password", "confiance": "Stay signed in on this trusted device",
        "bouton": "Sign in",
        "oubli": "Forgot your password? Ask your company administrator for a temporary password.",
        "hors": "Works offline", "langue": "Language",
    },
}


def decor(positions: list[tuple[int, int, int, float]]) -> str:
    return "".join(
        f'<div class="decor" aria-hidden="true" style="left: {x - r}px; top: {y - r}px; width: {2 * r}px; height: {2 * r}px; opacity: {o};"></div>'
        for x, y, r, o in positions
    )


DECOR_CONNEXION = [(455, 160, 205, 0.55), (455, 165, 165, 0.45), (180, 800, 190, 0.5)]
DECOR_ABONNEMENT = [(500, 150, 215, 0.5), (500, 160, 170, 0.45), (120, 700, 180, 0.4)]


def ecran_connexion(langue: str) -> str:
    t = TEXTES_CONNEXION[langue]
    fr_actif = "true" if langue == "fr" else "false"
    en_actif = "true" if langue == "en" else "false"
    suffixe = langue
    carte = (
        f'<form class="carte-verre carte-connexion" aria-labelledby="titre-carte-{suffixe}" onsubmit="return false;">'
        f'<h2 class="t-h2" id="titre-carte-{suffixe}">{t["carte"]}</h2>'
        f'<p class="t-legende">{t["accroche"]}</p>'
        f'<div class="groupe"><label class="libelle t-legende" for="id-{suffixe}">{t["id"]}</label>'
        f'<div class="champ champ-large champ-verre"><input id="id-{suffixe}" type="text" value="compta@exemple.cd" autocomplete="username"/></div></div>'
        f'<div class="groupe"><label class="libelle t-legende" for="mdp-{suffixe}">{t["mdp"]}</label>'
        f'<div class="champ champ-large champ-verre"><input id="mdp-{suffixe}" type="password" value="12345678" autocomplete="current-password"/></div></div>'
        f'<label class="case-ligne t-legende"><input class="case" type="checkbox"/>{t["confiance"]}</label>'
        f'<button class="btn-grand" type="submit">{t["bouton"]}</button>'
        f'<p class="note-centre t-legende">{t["oubli"]}</p>'
        '<div class="pilules-bas">'
        f'<span class="btn btn-sombre" role="status">{t["hors"]}</span>'
        f'<span class="btn btn-sombre" role="group" aria-label="{t["langue"]}" style="gap: var(--space-2);">'
        f'<button class="btn-texte" type="button" aria-pressed="{fr_actif}" lang="fr">FR</button>&middot;'
        f'<button class="btn-texte" type="button" aria-pressed="{en_actif}" lang="en">EN</button></span>'
        "</div></form>"
    )
    return (
        f'<div class="ecran-sombre" data-theme="sombre" lang="{t["lang"]}">{decor(DECOR_CONNEXION)}'
        f'<div class="sombre-contenu"><img class="logo-ecran" src="{logo("logo-blanc")}" alt="Vorpal Agency"/></div>'
        f'<p class="bienvenue" aria-hidden="true">{t["titre"]}</p>{carte}</div>'
    )


def ecran_abonnement() -> str:
    def interrupteur(libelle: str) -> str:
        return f'<input class="interrupteur" type="checkbox" role="switch" checked aria-label="{libelle}"/>'

    c1 = (
        '<section class="carte-verre carte-acces" aria-labelledby="t-abo"><h2 class="t-titre-carte" id="t-abo" style="color: var(--t-titre);">Abonnement</h2>'
        '<span class="etat etat-actif">Actif</span><p class="t-h1 valeur-date">30 juin 2027</p>'
        '<p class="t-legende">Échéance &middot; rappel affiché 15 jours avant</p>'
        '<button class="btn btn-sombre" type="button">Contacter Vorpal pour renouveler</button></section>'
    )
    c2 = (
        '<section class="carte-verre carte-acces" aria-labelledby="t-sup"><h2 class="t-titre-carte" id="t-sup" style="color: var(--t-titre);">Accès de support Vorpal</h2>'
        + interrupteur("Accès de support Vorpal")
        + '<p class="t-tableau" style="margin-top: var(--space-4);">Autorisé jusqu&rsquo;au 03/12/2026 (7 jours après l&rsquo;ouverture)</p>'
        '<p class="t-legende">Lecture seule &middot; l&rsquo;écriture demande un octroi distinct</p>'
        '<p style="margin-top: var(--space-4);"><button class="btn btn-lien t-tableau gras" type="button">Révoquer maintenant</button></p>'
        '<p class="t-legende" style="margin-top: var(--space-2);">Chaque action du support est marquée &laquo; support &raquo; dans le journal d&rsquo;audit.</p></section>'
    )
    c3 = (
        '<section class="carte-verre carte-acces" aria-labelledby="t-sau"><h2 class="t-titre-carte" id="t-sau" style="color: var(--t-titre);">Sauvegardes</h2>'
        + interrupteur("Sauvegardes automatiques")
        + '<p class="t-tableau" style="margin-top: var(--space-4);">Dernière sauvegarde : aujourd&rsquo;hui 02:00 &middot; vérifiée</p>'
        '<p class="t-legende">Conservation : 7 jours &middot; 8 semaines &middot; 3 mois</p><p class="t-legende">Copie hors serveur : active</p>'
        '<button class="btn btn-sombre" type="button">Télécharger l&rsquo;export complet</button></section>'
    )
    return (
        f'<div class="ecran-sombre" data-theme="sombre" lang="fr">{decor(DECOR_ABONNEMENT)}'
        '<div class="sombre-contenu" style="padding-top: var(--space-16);"><p class="t-sous-titre" style="margin-top: var(--space-3);">Abonnement et accès</p>'
        '<h1 class="t-h1" style="margin-top: var(--space-2);">Votre entreprise</h1>'
        f'<div class="pile-cartes">{c1}{c2}{c3}</div></div></div>'
    )


# --------------------------------------------------------------------------- pages
PAGES: list[dict[str, object]] = [
    {
        "fichier": "01-coquille.html", "titre": "Coquille applicative", "maquette": "Maquette 1", "n": 1,
        "legende": "Barre latérale pilotée par le catalogue (1), sélecteur d&rsquo;entreprise (2), recherche globale (3), état en ligne / hors ligne / synchronisation (4), notifications (5), profil (6), carte Abonnement (7). Noms et dates sont des exemples.",
        "contenu": lambda: f'<div class="doc-cadre">{ecran_coquille()}</div>',
    },
    {
        "fichier": "02-tableau-de-bord.html", "titre": "Tableau de bord", "maquette": "Maquette 1", "n": 2,
        "legende": "Noms, montants et dates sont des exemples. Barre latérale pilotée par le catalogue, sélecteur d&rsquo;entreprise, état de synchronisation, carte Abonnement.",
        "contenu": lambda: f'<div class="doc-cadre">{ecran_tableau_de_bord()}</div>',
    },
    {
        "fichier": "03-liste-factures.html", "titre": "Liste de factures façon Excel", "maquette": "Maquette 2", "n": 3,
        "legende": "1 Filtre par colonne &middot; 2 Tri multiple &middot; 3 Édition en ligne &middot; 4 Totaux par devise &middot; 5 Copier-coller depuis et vers Excel &middot; 6 Export .xlsx. Le bandeau en pointillé indique trois opérations en attente de synchronisation.",
        "contenu": lambda: f'<div class="doc-cadre">{ecran_liste_factures()}</div>',
    },
    {
        "fichier": "04-connexion.html", "titre": "Connexion : français et anglais", "maquette": "Maquette 3", "n": 4,
        "legende": "Cartes translucides réservées aux écrans sombres. À gauche le français, à droite l&rsquo;anglais (même écran, textes traduits). Identifiant et dates d&rsquo;exemple.",
        "contenu": lambda: f'<div class="doc-cadre deux">{ecran_connexion("fr")}{ecran_connexion("en")}</div>',
    },
    {
        "fichier": "05-abonnement-acces.html", "titre": "Abonnement et accès", "maquette": "Maquette 3", "n": 5,
        "legende": "Cartes translucides réservées aux écrans sombres. Aucun prix n&rsquo;est affiché : les tarifs ne sont pas décidés. Dates d&rsquo;exemple.",
        "contenu": lambda: f'<div class="doc-cadre">{ecran_abonnement()}</div>',
    },
]


def page_html(titre_doc: str, corps: str, theme: str = "clair") -> str:
    return (
        f'<!DOCTYPE html>\n<html lang="fr" data-theme="{theme}">\n<head>\n<meta charset="utf-8"/>\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>\n'
        f"<title>{titre_doc}</title>\n<style>\n{css_jetons()}\n{COMPOSANTS_CSS.read_text(encoding='utf-8')}\n</style>\n</head>\n"
        f"<body>\n{corps}\n</body>\n</html>\n"
    )


def entete_doc() -> str:
    return (
        '<header class="doc-entete"><span>Vorpal Business Management &middot; Annexe B (projet) &middot; Direction visuelle E0</span>'
        f'<img src="{logo("logo-noir-va")}" alt="Vorpal"/></header>'
    )


def pied_doc(n: int) -> str:
    return (
        f'<footer class="doc-pied"><span>E0 &middot; Direction A &middot; {DATE_DOC} &middot; En revue, non validée</span><b>{n:02d}</b></footer>'
    )


def construire() -> dict[str, str]:
    sortie: dict[str, str] = {}
    for p in PAGES:
        n = int(str(p["n"]))
        contenu = p["contenu"]
        assert callable(contenu)
        corps = (
            '<div class="doc">'
            + entete_doc()
            + f'<p class="t-sous-titre doc-sur">Écran {n} sur 5 &middot; {p["maquette"]} &middot; Direction A &middot; À valider</p>'
            + f'<h1 class="doc-titre">{p["titre"]}</h1>'
            + str(contenu())
            + f'<p class="doc-legende">{p["legende"]}</p>'
            + pied_doc(n)
            + "</div>"
        )
        sortie[str(p["fichier"])] = page_html(f'{p["titre"]} &middot; Vorpal Direction A', corps)
    liens = "".join(
        f'<li><a href="{p["fichier"]}"><span class="gras">{int(str(p["n"])):02d}</span><span>{p["titre"]}</span>'
        f'<span class="t-legende rangee-fin">{p["maquette"]}</span></a></li>'
        for p in PAGES
    )
    index = (
        '<div class="doc">'
        + entete_doc()
        + '<p class="t-sous-titre doc-sur">Brique E0 &middot; Direction A &middot; À valider</p><h1 class="doc-titre">Maquettes des cinq écrans</h1>'
        '<p class="t-secondaire">Reproduction des maquettes du cahier de conception v1.1 (pages 13 à 15). Chaque page est autonome et ouvrable hors ligne.</p>'
        f'<ul class="index-liste">{liens}</ul>' + pied_doc(0).replace("<b>00</b>", "<b>Index</b>") + "</div>"
    )
    sortie["index.html"] = page_html("Maquettes E0 &middot; Vorpal Direction A", index)
    return sortie


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="vérifie que les pages sont à jour, sans écrire")
    args = parser.parse_args(argv)
    pages = construire()
    perimees = [nom for nom, contenu in pages.items() if not (DOSSIER / nom).is_file() or (DOSSIER / nom).read_text(encoding="utf-8") != contenu]
    if args.check:
        if perimees:
            print("Pages périmées ou absentes : " + ", ".join(perimees) + "\nRelancer : python scripts/build_mockups.py", file=sys.stderr)
            return 1
        print(f"Maquettes à jour ({len(pages)} pages).")
        return 0
    for nom, contenu in pages.items():
        (DOSSIER / nom).write_text(contenu, encoding="utf-8")
    print(f"{len(pages)} pages écrites dans {DOSSIER.relative_to(RACINE)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
