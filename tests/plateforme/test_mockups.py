"""Brique E0 : maquettes HTML/PDF des cinq ecrans et feuille de composants.

Ces tests verrouillent la regle "aucun style improvise" (cahier 6.5) : aucune couleur litterale,
aucune ressource externe, toutes les variables CSS existent dans tokens.css, pages a jour par
rapport au script. Ils verifient aussi l'accessibilite de base et la fidelite au contenu du
cahier v1.1 (pages 13 a 15). Ils ne dependent ni de SQLAlchemy ni de PostgreSQL ni de Chromium.
"""

from __future__ import annotations

import html
import importlib.util
import re
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_mockups.py"
DOSSIER = ROOT / "docs" / "design" / "maquettes"
TOKENS_CSS = ROOT / "web" / "src" / "design" / "tokens.css"
COMPOSANTS = DOSSIER / "composants.css"
INVENTAIRE = ROOT / "docs" / "design" / "inventaire-composants.md"

ECRANS = [
    "01-coquille.html",
    "02-tableau-de-bord.html",
    "03-liste-factures.html",
    "04-connexion.html",
    "05-abonnement-acces.html",
]

# Couleurs nommees CSS interdites dans les maquettes (transparent et currentColor restent permis).
COULEURS_NOMMEES = {
    "white", "black", "red", "green", "blue", "gray", "grey", "silver", "yellow", "orange",
    "purple", "pink", "brown", "navy", "teal", "lime", "maroon", "olive", "aqua", "fuchsia",
    "gainsboro", "whitesmoke", "lightgray", "lightgrey", "darkgray", "darkgrey", "dimgray",
    "dimgrey", "ghostwhite", "snow", "ivory",
}  # fmt: skip


def charger_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_mockups", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = charger_script()
PAGES: dict[str, str] = build.construire()
TOKENS = TOKENS_CSS.read_text(encoding="utf-8")
CSS = COMPOSANTS.read_text(encoding="utf-8")


def sans_commentaires(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def sans_data_uri(texte: str) -> str:
    return re.sub(r"data:[a-z/0-9+.-]+;base64,[A-Za-z0-9+/=]+", "DATA", texte)


def corps_sans_jetons(page: str) -> str:
    """Page sans le bloc tokens.css (seul endroit ou les couleurs litterales sont permises)."""
    brut = build.css_jetons()
    assert brut in page, "tokens.css (avec polices en data URI) doit etre inclus tel quel"
    return sans_data_uri(page.replace(brut, ""))


def declarations(css: str) -> list[tuple[str, str]]:
    """Paires (propriete, valeur) de toutes les declarations d'une feuille de style."""
    sortie: list[tuple[str, str]] = []
    for bloc in re.findall(r"\{([^{}]*)\}", sans_commentaires(css)):
        for decl in bloc.split(";"):
            if ":" in decl:
                prop, valeur = decl.split(":", 1)
                sortie.append((prop.strip(), valeur.strip()))
    return sortie


def styles_en_ligne(page: str) -> list[tuple[str, str]]:
    sortie: list[tuple[str, str]] = []
    for style in re.findall(r'style="([^"]*)"', sans_data_uri(page)):
        sortie += declarations("x{" + style + "}")
    return sortie


def toutes_declarations() -> list[tuple[str, str]]:
    decls = declarations(CSS)
    for page in PAGES.values():
        decls += styles_en_ligne(page)
    return decls


class Analyse(HTMLParser):
    """Collecte les elements pour les controles d'accessibilite et de structure."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.balises: list[tuple[str, dict[str, str | None]]] = []
        self.pile: list[tuple[str, dict[str, str | None]]] = []
        self.dans_label: list[bool] = []
        self.texte_par_bouton: list[tuple[dict[str, str | None], str]] = []
        self._bouton: tuple[dict[str, str | None], list[str]] | None = None
        self.labels_for: set[str] = set()
        self.verre_hors_sombre: list[str] = []
        self.inputs: list[tuple[dict[str, str | None], bool]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        self.balises.append((tag, a))
        if tag == "label" and a.get("for"):
            self.labels_for.add(str(a["for"]))
        if "carte-verre" in str(a.get("class", "")).split():
            if not any(
                "ecran-sombre" in str(x.get("class", "")).split() for _, x in self.pile
            ):
                self.verre_hors_sombre.append(tag)
        if tag == "input":
            dans_label = any(t == "label" for t, _ in self.pile)
            self.inputs.append((a, dans_label))
        if tag == "button":
            self._bouton = (a, [])
        if tag not in {"input", "img", "meta", "path", "rect", "circle", "br", "hr"}:
            self.pile.append((tag, a))

    def handle_endtag(self, tag: str) -> None:
        if tag == "button" and self._bouton is not None:
            self.texte_par_bouton.append((self._bouton[0], "".join(self._bouton[1]).strip()))
            self._bouton = None
        for i in range(len(self.pile) - 1, -1, -1):
            if self.pile[i][0] == tag:
                del self.pile[i:]
                break

    def handle_data(self, data: str) -> None:
        if self._bouton is not None:
            self._bouton[1].append(data)


def analyser(nom: str) -> Analyse:
    a = Analyse()
    a.feed(sans_data_uri(PAGES[nom]))
    return a


def texte_visible(nom: str) -> str:
    brut = re.sub(r"<style.*?</style>", "", sans_data_uri(PAGES[nom]), flags=re.S)
    valeurs = " ".join(re.findall(r'(?:value|placeholder)="([^"]*)"', brut))
    brut = re.sub(r"<[^>]+>", " ", brut) + " " + valeurs
    return re.sub(r"\s+", " ", html.unescape(brut).replace("\u00a0", " ")).strip()


# --------------------------------------------------------------------------- livraison et fraicheur
def test_six_pages_generees_et_a_jour() -> None:
    attendues = set(ECRANS) | {"index.html"}
    assert set(PAGES) == attendues
    for nom, contenu in PAGES.items():
        sur_disque = (DOSSIER / nom).read_text(encoding="utf-8")
        assert sur_disque == contenu, f"{nom} perime : relancer python scripts/build_mockups.py"


def test_generation_deterministe() -> None:
    assert build.construire() == PAGES


def test_pdf_present_pour_chaque_ecran() -> None:
    for nom in ECRANS:
        pdf = DOSSIER / "pdf" / nom.replace(".html", ".pdf")
        assert pdf.is_file(), f"PDF manquant : {pdf.name}"
        contenu = pdf.read_bytes()
        assert contenu.startswith(b"%PDF"), pdf.name
        pages = len(re.findall(rb"/Type\s*/Page[^s]", contenu))
        assert pages == 1, f"{pdf.name} : une maquette = une page (trouve {pages})"


# --------------------------------------------------------------------------- aucun style improvise
def test_aucune_couleur_litterale_hors_tokens() -> None:
    sources = {"composants.css": sans_commentaires(CSS)}
    sources.update({nom: corps_sans_jetons(page) for nom, page in PAGES.items()})
    for nom, texte in sources.items():
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", texte), f"{nom} : couleur hexadecimale"
        assert not re.search(r"\b(rgb|rgba|hsl|hsla|hwb|lab|lch)\(", texte), f"{nom} : rgb()/hsl()"


def test_aucune_couleur_nommee() -> None:
    for prop, valeur in toutes_declarations():
        mots = set(re.findall(r"[a-z]+", re.sub(r"var\([^)]*\)", "", valeur.lower())))
        interdits = mots & COULEURS_NOMMEES
        assert not interdits, f"{prop}: {valeur} contient {interdits}"


def test_aucune_ressource_externe() -> None:
    for nom, page in PAGES.items():
        sans = sans_data_uri(page)
        assert not re.search(r"https?://", sans), f"{nom} : URL externe"
        assert "//cdn" not in sans, nom
        assert "@import" not in sans, nom
        for balise in ("<link", "<script", "<iframe", "<object", "<embed"):
            assert balise not in sans, f"{nom} : {balise}"
        for url in re.findall(r"url\(([^)]*)\)", sans):
            assert url.strip("\"'") == "DATA", f"{nom} : url() non autonome ({url})"
        assert "./fonts/" not in sans, f"{nom} : police non integree"


def test_toutes_les_variables_css_existent_dans_tokens() -> None:
    definies = set(re.findall(r"(--[a-z0-9-]+)\s*:", TOKENS))
    assert definies, "tokens.css vide ?"
    utilisees = set(re.findall(r"var\((--[a-z0-9-]+)", CSS))
    for page in PAGES.values():
        utilisees |= set(re.findall(r"var\((--[a-z0-9-]+)", corps_sans_jetons(page)))
    inconnues = utilisees - definies
    assert not inconnues, f"variables absentes de tokens.css : {sorted(inconnues)}"
    assert len(utilisees) > 40, "la feuille de composants doit s'appuyer sur les jetons"


def test_la_feuille_ne_definit_aucune_variable_propre() -> None:
    assert not re.findall(r"(?m)^\s*(--[a-z0-9-]+)\s*:", sans_commentaires(CSS))
    for page in PAGES.values():
        assert "style=\"--" not in page


def test_polices_et_tailles_viennent_des_jetons() -> None:
    for prop, valeur in toutes_declarations():
        brut = re.sub(r"var\([^)]*\)", "VAR", valeur)
        if prop == "font-family":
            raise AssertionError(f"font-family en dur interdit : {valeur}")
        if prop == "font-size":
            assert "VAR" in brut, f"font-size en dur : {valeur}"
        if prop == "font" and brut == "inherit":
            continue
        if prop == "font":
            assert not re.search(r"\b\d+(\.\d+)?px\b", brut), f"taille en dur dans font : {valeur}"
            assert "VAR" in brut, f"font sans jeton : {valeur}"
        if prop == "border-radius":
            assert "VAR" in brut or re.fullmatch(r"0|50%|calc\(.*\)", brut), f"rayon : {valeur}"
        if prop == "letter-spacing":
            assert "VAR" in brut, f"letter-spacing en dur : {valeur}"


def test_une_seule_ombre_et_pas_d_animation() -> None:
    for prop, valeur in toutes_declarations():
        if prop == "box-shadow":
            assert valeur == "var(--shadow-carte)", f"ombre improvisee : {valeur}"
        if prop == "text-shadow":
            raise AssertionError("text-shadow interdit")
        if prop in {"animation", "animation-name"}:
            raise AssertionError("aucune animation decorative")
        if prop == "transition":
            assert "var(--motion-duree)" in valeur, f"duree de transition en dur : {valeur}"
    assert "@keyframes" not in CSS


def test_effet_de_verre_reserve_aux_ecrans_sombres() -> None:
    for nom in ECRANS:
        assert analyser(nom).verre_hors_sombre == [], f"{nom} : carte translucide sur ecran clair"
    for nom in ("01-coquille.html", "02-tableau-de-bord.html", "03-liste-factures.html"):
        assert "carte-verre" not in re.sub(r"<style.*?</style>", "", PAGES[nom], flags=re.S)
    flous = [(p, v) for p, v in declarations(CSS) if "backdrop-filter" in p]
    assert flous
    assert all(v in {"blur(var(--glass-flou))", "none"} for _, v in flous)


def test_aucun_effet_sur_le_logo() -> None:
    interdits = {"filter", "opacity", "transform", "mix-blend-mode", "box-shadow", "rotate", "mask"}
    for selecteur, bloc in re.findall(r"([^{}]+)\{([^{}]*)\}", sans_commentaires(CSS)):
        if "logo" in selecteur or "marque img" in selecteur:
            props = {d.split(":", 1)[0].strip() for d in bloc.split(";") if ":" in d}
            assert not (props & interdits), f"effet sur le logo : {selecteur.strip()} {props}"
    for nom in ECRANS:
        for img in re.findall(r"<img [^>]*>", sans_data_uri(PAGES[nom])):
            assert "style=" not in img, f"{nom} : style sur une image/logo"


def test_le_gris_acier_n_est_jamais_une_couleur_de_texte() -> None:
    for prop, valeur in toutes_declarations():
        if prop == "color":
            assert "gris-acier" not in valeur, f"texte en gris acier : {valeur}"
    # --t-legende (gris acier) : seulement avec la taille de legende (12 px minimum).
    for bloc in re.findall(r"\{([^{}]*)\}", sans_commentaires(CSS)):
        if re.search(r"color:\s*var\(--t-legende\)", bloc):
            assert "--text-legende-size" in bloc, f"legende sans taille de legende : {bloc[:60]}"


# --------------------------------------------------------------------------- accessibilite
def test_langue_titre_et_structure() -> None:
    for nom, page in PAGES.items():
        assert page.startswith("<!DOCTYPE html>"), nom
        assert re.search(r'<html lang="fr"', page), nom
        assert re.search(r"<title>[^<]+</title>", page), nom
        assert 'name="viewport"' in page, nom
    for nom in ECRANS:
        assert len(re.findall(r"<h1[ >]", PAGES[nom])) >= 1, nom


def test_champs_boutons_images_et_icones_accessibles() -> None:
    for nom in ECRANS:
        a = analyser(nom)
        for attrs, dans_label in a.inputs:
            if attrs.get("type") in {"hidden"}:
                continue
            etiquete = (
                attrs.get("aria-label")
                or dans_label
                or (attrs.get("id") and attrs["id"] in a.labels_for)
            )
            assert etiquete, f"{nom} : champ sans libelle {attrs}"
        for attrs, texte in a.texte_par_bouton:
            assert texte or attrs.get("aria-label"), f"{nom} : bouton sans nom {attrs}"
        for tag, attrs in a.balises:
            if tag == "img":
                assert attrs.get("alt"), f"{nom} : image sans alt"
            if tag == "svg":
                assert attrs.get("aria-hidden") == "true", f"{nom} : icone non decorative"


def test_etats_portes_par_le_libelle_et_non_par_la_couleur() -> None:
    page = PAGES["03-liste-factures.html"]
    for classe, libelle in (
        ("etat-payee", "Payée"),
        ("etat-emise", "Émise"),
        ("etat-en-retard", "En retard"),
        ("etat-brouillon", "Brouillon"),
    ):
        trouves = re.findall(rf'class="etat {classe}">([^<]*)<', page)
        assert trouves, f"etat {classe} absent"
        assert all(html.unescape(t) == libelle for t in trouves), (classe, trouves)
    assert "var(--state-en-retard-prefixe)" in CSS  # le "!" accompagne la pastille grise
    assert "dashed" in TOKENS and "--state-brouillon-bordure" in CSS


def test_focus_visible_et_ordre_de_tabulation() -> None:
    assert re.search(r":focus-visible\s*\{[^}]*var\(--focus-epaisseur\)[^}]*var\(--t-focus\)", CSS)
    assert ":focus-within" in CSS  # champs (le focus est sur l'input a l'interieur)
    for nom in ECRANS:
        for tag, attrs in analyser(nom).balises:
            tabindex = attrs.get("tabindex")
            assert tabindex in {None, "0", "-1"}, f"{nom} : tabindex positif ({tabindex})"
            assert not (tag == "div" and attrs.get("onclick")), nom


def test_navigation_et_regions() -> None:
    for nom in ECRANS[:3]:
        page = PAGES[nom]
        assert 'aria-label="Navigation principale"' in page, nom
        assert 'aria-current="page"' in page, nom
        assert "<main" in page, nom
    assert 'lang="en"' in PAGES["04-connexion.html"]


# --------------------------------------------------------------------------- fidelite au cahier v1.1
def test_ecran_tableau_de_bord_contenu_du_cahier() -> None:
    t = texte_visible("02-tableau-de-bord.html")
    for attendu in (
        "Tableau de bord", "Ventes", "Achats", "Stock", "Comptabilité", "Rapports",
        "Abonnement", "Actif jusqu\u2019au 30 juin 2027", "Gérer", "Paramètres", "Aide",
        "Déconnexion", "SARL Exemple", "Rechercher", "En ligne \u00b7 à jour", "SJ",
        "Jour", "Semaine", "Mois", "Année", "1 nov. 2026 \u2013 30 nov. 2026",
        "Chiffre d\u2019affaires", "23 902,00 USD", "+ 4,2 % vs octobre", "18 410,00 USD",
        "11 730,00 USD", "\u2212 2,9 % vs octobre", "12 articles", "3 de plus que la semaine passée",
        "Chiffre d\u2019affaires par mois (USD)", "23,9K", "Créances par ancienneté",
        "0 \u2013 30 jours", "6 420,00", "31 \u2013 60 jours", "3 180,00", "61 \u2013 90 jours",
        "1 480,00", "Plus de 90 jours", "650,00",
        "Calculé à partir des agrégats réconciliés \u00b7 mis à jour à 06:00",
        "Dernières factures", "Voir tout", "FA-2026-0412", "Société Kasaï Négoce",
        "FA-2026-0411", "Établissements Mwamba", "3 850 000,00", "FA-2026-0409",
        "Coopérative Lufira", "880,50", "Épicerie Bakari", "215,00",
        "Payée", "Émise", "En retard", "Brouillon",
    ):  # fmt: skip
        assert attendu in t, f"manquant dans l'ecran 2 : {attendu!r}"
    mois = re.findall(r'class="graph-mois">(.*?)</div>', PAGES["02-tableau-de-bord.html"], re.S)
    assert mois
    libelles = re.findall(r">([^<]+)</span>", mois[0])
    assert [html.unescape(x) for x in libelles] == ["Juin", "Juil.", "Août", "Sept.", "Oct.", "Nov."]
    assert 'aria-pressed="true">Mois<' in PAGES["02-tableau-de-bord.html"]


def test_creances_proportionnelles_aux_montants() -> None:
    page = PAGES["02-tableau-de-bord.html"]
    largeurs = [float(x) for x in re.findall(r'<i(?: class="secondaire")? style="width: ([\d.]+)%', page)]
    montants = [6420.0, 3180.0, 1480.0, 650.0]
    assert len(largeurs) == 4
    for largeur, m in zip(largeurs, montants, strict=True):
        assert abs(largeur - 100 * m / montants[0]) < 0.6, (largeur, m)
    assert sum(montants) == 11730.0


def test_ecran_liste_de_factures_contenu_du_cahier() -> None:
    t = texte_visible("03-liste-factures.html")
    for attendu in (
        "Ventes \u203a Factures", "Clients", "Devis", "Commandes", "Factures", "Paiements",
        "Impayés", "+ Nouvelle facture", "Importer Excel", "Exporter .xlsx",
        "Statut : toutes", "Devise : USD \u00b7 CDF", "Période : novembre 2026", "Colonnes",
        "Vues", "Hors ligne \u00b7 3 en attente", "Totaux USD (6 factures)", "9 854,50",
        "4 714,50", "Totaux CDF (2 factures)", "8 410 000,00", "3 850 000,00",
        "1 \u2013 9 sur 1 284 \u00b7 1 ligne sélectionnée \u00b7 Ctrl + C copie vers Excel",
        "Préc.", "Suiv.", "Société Kasaï Négo", "FA-2026-0410", "FA-2026-0405", "Transports Katanga",
        "4 560 000,00", "2 615,00", "3 100,00", "1 004,00", "1 000,00",
    ):  # fmt: skip
        assert attendu in t, f"manquant dans l'ecran 3 : {attendu!r}"
    page = PAGES["03-liste-factures.html"]
    assert len(re.findall(r'class="repere repere-bord"', page)) == 6
    numeros = re.findall(r'class="repere repere-bord" aria-hidden="true">(\d)<', page)
    assert sorted(numeros) == ["1", "2", "3", "4", "5", "6"]
    assert len(re.findall(r'class="case"', page)) == 10  # 9 lignes + "tout selectionner"
    assert page.count(" checked/>") == 1
    assert 'class="cellule-edition"' in page
    assert 'class="pilule-etat-sync"' in page  # bandeau hors ligne (pointille)


def test_ecran_connexion_francais_et_anglais() -> None:
    page = PAGES["04-connexion.html"]
    t = texte_visible("04-connexion.html")
    for attendu in (
        "Bienvenue", "Se connecter", "Entrez dans votre zone de performance", "Identifiant",
        "compta@exemple.cd", "Mot de passe", "Rester connecté sur cet appareil de confiance",
        "Mot de passe oublié ? Demandez un mot de passe temporaire à l\u2019administrateur de votre entreprise.",
        "Fonctionne hors ligne", "FR", "EN",
        "Welcome", "Sign in", "Username", "Password", "Stay signed in on this trusted device",
        "Forgot your password? Ask your company administrator for a temporary password.",
        "Works offline",
    ):  # fmt: skip
        assert attendu in t, f"manquant dans l'ecran 4 : {attendu!r}"
    assert page.count('class="carte-verre carte-connexion"') == 2
    assert page.count('lang="fr"') >= 3 and 'lang="en"' in page
    assert 'type="password"' in page
    assert re.search(r'alt="Vorpal Agency"', page)


def test_ecran_abonnement_et_acces_contenu_du_cahier() -> None:
    t = texte_visible("05-abonnement-acces.html")
    for attendu in (
        "Abonnement et accès", "Votre entreprise", "Abonnement", "Actif", "30 juin 2027",
        "Échéance \u00b7 rappel affiché 15 jours avant", "Contacter Vorpal pour renouveler",
        "Accès de support Vorpal", "Autorisé jusqu\u2019au 03/12/2026 (7 jours après l\u2019ouverture)",
        "Lecture seule \u00b7 l\u2019écriture demande un octroi distinct", "Révoquer maintenant",
        "Chaque action du support est marquée \u00ab support \u00bb dans le journal d\u2019audit.",
        "Sauvegardes", "Dernière sauvegarde : aujourd\u2019hui 02:00 \u00b7 vérifiée",
        "Conservation : 7 jours \u00b7 8 semaines \u00b7 3 mois", "Copie hors serveur : active",
        "Télécharger l\u2019export complet",
    ):  # fmt: skip
        assert attendu in t, f"manquant dans l'ecran 5 : {attendu!r}"
    page = PAGES["05-abonnement-acces.html"]
    assert page.count('role="switch"') == 2
    assert page.count('class="carte-verre carte-acces"') == 3
    # Les tarifs ne sont pas decides : aucun prix ni devise sur cet ecran.
    assert not re.search(r"\b(USD|CDF|FC)\b|\$|\u20ac", t), "aucun prix ne doit etre affiche"


def test_ecran_coquille_reperes() -> None:
    page = PAGES["01-coquille.html"]
    numeros = re.findall(r'class="repere repere-bord" aria-hidden="true">(\d)<', page)
    assert sorted(numeros) == ["1", "2", "3", "4", "5", "6", "7"]
    assert 'aria-haspopup="listbox"' in page  # selecteur d'entreprise
    assert 'aria-label="Notifications"' in page


def test_index_renvoie_vers_les_cinq_ecrans() -> None:
    index = PAGES["index.html"]
    for nom in ECRANS:
        assert f'href="{nom}"' in index
    assert "À valider" in html.unescape(index)


def test_mentions_de_validation_sur_chaque_page() -> None:
    for nom in ECRANS:
        t = texte_visible(nom)
        assert "Direction A" in t, nom
        assert "À valider" in t, nom
        assert "non validée" in t, nom  # E0 n'est terminee qu'a la validation ecrite de Josh


def test_aucun_rouge_ni_couleur_hors_palette() -> None:
    # La palette est verrouillee par test_design_tokens.py ; ici on verifie qu'aucune
    # maquette ne s'appuie sur une variable de couleur qui n'est pas dans la charte.
    palette = {"noir-vorpal", "graphite", "noir-75", "gris-acier", "gris-perle", "gris-brume", "blanc"}
    utilisees = set(re.findall(r"var\(--color-([a-z0-9-]+)\)", CSS))
    assert utilisees <= palette, utilisees - palette


# --------------------------------------------------------------------------- scripts et inventaire
def test_script_check_passe() -> None:
    assert build.main(["--check"]) == 0


def test_script_sans_dependance_externe() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    importes = set(re.findall(r"^(?:from|import)\s+([a-z_0-9]+)", source, re.M))
    assert importes <= {
        "__future__", "argparse", "base64", "re", "sys", "collections", "pathlib",
    }, importes  # fmt: skip


def test_inventaire_des_composants_complet() -> None:
    texte = INVENTAIRE.read_text(encoding="utf-8")
    classes = (
        "btn", "filtre", "champ", "etat", "carte-verre", "carte", "carte-accent", "interrupteur",
        "selecteur", "progres", "bandeau-hors-ligne", "modale", "notification", "case",
        "nav-item", "barre-laterale", "kpi", "barre", "infobulle", "repere", "avatar",
        "pilule-etat-sync", "tableau", "cellule-edition", "page-btn",
    )  # fmt: skip
    for classe in classes:
        assert f".{classe}" in CSS, f"classe .{classe} absente de composants.css"
        assert f"`.{classe}`" in texte, f"classe .{classe} absente de l'inventaire"
    for mot in (
        "Boutons", "Champs", "Filtres", "Pilules d", "Modale", "notification", "Bandeau hors ligne",
        "Carte translucide", "Interrupteur", "Sélecteur d", "Barre de progression",
    ):  # fmt: skip
        assert mot in texte, f"composant absent de l'inventaire : {mot}"
    for section in ("Rôle", "États", "Jetons", "Accessibilité", "Écrans"):
        assert texte.count(section) >= 10, f"rubrique {section} insuffisamment renseignee"
