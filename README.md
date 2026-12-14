# Gwiriek

Gestion libre et auto-hébergeable des équipements de protection individuelle (EPI) pour les
petites entreprises de travaux sur cordes : inventaire, fiches de vie, vérifications périodiques
et registre de sécurité.

*Gwiriek* vient du breton *gwiriañ*, « vérifier ».

> Free, self-hosted PPE management for small rope access companies: inventory, life records,
> periodic inspections and safety register. Django application driven from a French admin
> interface, a `gwiriek` command line and an MCP server, all calling the same business
> services. Install with `uv sync`, then see the commands below.

## Sommaire

- [Fonctions](#fonctions)
- [Installation](#installation)
- [Configuration](#configuration)
- [Lancement](#lancement)
- [Mise en production](#mise-en-production)
- [Ligne de commande](#ligne-de-commande)
- [Serveur MCP](#serveur-mcp)
- [Fin de vie calculée](#fin-de-vie-calculée)
- [Vérifications périodiques](#vérifications-périodiques)
- [Registre de sécurité](#registre-de-sécurité)
- [Pages terrain et étiquettes QR](#pages-terrain-et-étiquettes-qr)
- [Import CSV](#import-csv)
- [Export complet](#export-complet)
- [Alertes par e-mail](#alertes-par-e-mail)
- [Développement](#développement)
- [Licence](#licence)

## Fonctions

- **Catalogue** : fabricants, modèles, famille, normes EN, durées de vie du fabricant (depuis
  la fabrication, stockage maximal, durée d'utilisation), notice, procédure et points de
  contrôle.
- **Articles** : n° de série ou de lot, marquage interne, dates de fabrication, d'achat et de
  mise en service, champs propres aux cordes (diamètre, longueur, type A/B, terminaisons),
  pièces jointes.
- **Statuts** : en stock, en service, à surveiller, quarantaine, rebuté. Chaque changement
  est inscrit dans un journal d'audit non modifiable (auteur, date, motif).
- **Affectations** datées à une personne, un chantier ou au stock, avec historique.
- **Vérificateurs** : liste des personnes qualifiées (R4323-100), internes ou externes, avec
  habilitation écrite (date, référence ou document, échéance éventuelle) et périmètre par
  familles d'EPI ; export CSV.
- **Vérifications périodiques** : points de contrôle du modèle figés dans l'enregistrement,
  décision en 4 états (valide, à surveiller, quarantaine, rebut) appliquée au statut de
  l'article, rapport externe joint ou date et lieu d'archivage, prochaine échéance calculée.
  Une vérification enregistrée n'est plus modifiable.
- **Fin de vie calculée** et **échéances** : fins de vie et vérifications dépassées ou
  proches, stock compris, et fins de vie impossibles à calculer faute de données.
- **Registre de sécurité** : fiches de vie en PDF (une page de garde, une fiche par article) ou
  en CSV (une ligne par vérification), complètes ou par campagne de vérification, avec les
  champs du guide Copalme ; articles rebutés conservés 5 ans.
- **Pages terrain** : étiquettes QR à coller sur les EPI, fiche de l'article et saisie d'une
  vérification au téléphone (points de contrôle, décision, signature du vérificateur).
- **Import CSV** : reprise d'un parc existant depuis un tableur (CSV libre, en-têtes français
  reconnus), tout ou rien, avec essai à blanc.
- **Export complet** : toutes les données en JSON, ou une archive ZIP avec les fichiers joints,
  pour partir avec ses données ou garder une sauvegarde.
- **Alertes par e-mail** : récapitulatif des échéances, à planifier avec cron ou systemd.
- **Interfaces** : admin Django en français ou en anglais (sélecteur dans l'en-tête, langue du navigateur par défaut), commande `gwiriek`, serveur MCP. La CLI et le serveur MCP suivent `GWIRIEK_LANGUAGE_CODE` (`fr` par défaut, `en` possible).

## Installation

Prérequis : Python 3.12 ou plus récent et [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Snowballe/gwiriek.git
cd gwiriek
uv sync                      # ajouter --extra postgres pour PostgreSQL
uv run gwiriek manage migrate
uv run gwiriek manage load_demo_data   # facultatif : catalogue et articles de démonstration
```

## Configuration

La configuration passe par des variables d'environnement `GWIRIEK_*`, décrites dans
[`.env.example`](.env.example). Pour utiliser un fichier :

```bash
cp .env.example .env
uv run --env-file .env gwiriek articles list
```

Les e-mails passent par `GWIRIEK_EMAIL_BACKEND` (par défaut la console, qui les affiche au
lieu de les envoyer) et les variables `GWIRIEK_EMAIL_*` ; les destinataires des alertes par
`GWIRIEK_ALERT_RECIPIENTS`.

Sans `GWIRIEK_DATABASE_URL`, la base est le fichier SQLite `db.sqlite3` du projet. Sans
`GWIRIEK_SECRET_KEY`, une clé éphémère est générée : la CLI et le serveur MCP fonctionnent,
mais les sessions de l'admin ne survivent pas à un redémarrage (`check --deploy` le signale).

### Apparence de l'instance

- `GWIRIEK_COMPANY_NAME` remplace « Gwiriek » dans l'en-tête de l'admin et des pages terrain.
- `GWIRIEK_THEME_CSS` : chemin d'une feuille de style qui redéfinit les variables de couleur
  de l'admin (`--primary`, `--header-bg`, `--link-fg`…, voir le `base.css` de l'admin Django)
  et des pages terrain (`--bg`, `--fg`, `--brand`, `--card`…, voir `field.css`), en clair et
  en sombre. Elle est écrite dans chaque page, donc gardée hors ligne avec elle ; elle ne doit
  pas contenir `</`. L'élément vide `.gwiriek-logo` des deux en-têtes peut y recevoir un logo
  (`display: inline-block` et `background-image`, en `data:` pour qu'il marche hors ligne).
- `GWIRIEK_THEME_COLOR` et `GWIRIEK_THEME_BACKGROUND` (`#rrggbb`) : barre de titre et écran
  de démarrage de l'application installée.

## Lancement

```bash
uv run gwiriek manage createsuperuser
uv run gwiriek manage runserver      # admin sur http://127.0.0.1:8000/
```

`gwiriek manage <commande>` transmet la commande à Django, comme `python manage.py`.

Pour essayer depuis un téléphone sur le même réseau :
`GWIRIEK_ALLOWED_HOSTS=192.168.1.20 uv run gwiriek manage runserver 0.0.0.0:8000` (remplacez
par l'adresse de la machine), puis ouvrez `http://192.168.1.20:8000/` sur le téléphone.

## Mise en production

Gwiriek se sert avec gunicorn (inclus), derrière un proxy inverse qui termine le TLS (Caddy,
nginx). WhiteNoise sert les fichiers statiques depuis l'application : le proxy n'a besoin
d'aucun accès aux fichiers. Les fichiers déposés (pièces jointes, rapports, habilitations)
ne sont servis qu'aux comptes de l'admin connectés.

```bash
uv sync --locked --extra postgres        # sans --extra pour SQLite
uv run --env-file .env gwiriek manage migrate
uv run --env-file .env gwiriek manage collectstatic --noinput
uv run --env-file .env gwiriek manage check --deploy
uv run --env-file .env gwiriek manage createsuperuser
```

Variables à régler dans `.env` en plus de la base et des e-mails :

| Variable | Rôle |
|---|---|
| `GWIRIEK_SECRET_KEY` | clé secrète persistante |
| `GWIRIEK_ALLOWED_HOSTS` | nom servi, ex. `epi.example.org` |
| `GWIRIEK_CSRF_TRUSTED_ORIGINS` | origine HTTPS, ex. `https://epi.example.org` |
| `GWIRIEK_HTTPS` | `true` derrière un proxy TLS qui transmet `X-Forwarded-Proto` : cookies sécurisés, redirection vers HTTPS |
| `GWIRIEK_HSTS_SECONDS` | HSTS envoyé par Gwiriek (0 par défaut : laissé au proxy) |
| `GWIRIEK_STATIC_ROOT`, `GWIRIEK_MEDIA_ROOT` | fichiers statiques collectés, fichiers déposés (à sauvegarder) |
| `GWIRIEK_SILENCED_SYSTEM_CHECKS` | contrôles à taire, ex. `mail.E001` pour une instance sans e-mail, `security.W004` si le proxy envoie HSTS |

N'activez `GWIRIEK_HTTPS` que si toutes les requêtes passent par le proxy : l'en-tête
`X-Forwarded-Proto` est cru sur parole.

Service systemd, `/etc/systemd/system/gwiriek.service` :

```ini
[Unit]
Description=Gwiriek (gunicorn)
After=network-online.target
Wants=network-online.target

[Service]
User=gwiriek
Group=gwiriek
WorkingDirectory=/opt/gwiriek
EnvironmentFile=/opt/gwiriek/.env
ExecStart=/opt/gwiriek/.venv/bin/gunicorn gwiriek.wsgi:application --bind 0.0.0.0:8000 --workers 3
Restart=on-failure
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/gwiriek

[Install]
WantedBy=multi-user.target
```

Avec `GWIRIEK_MEDIA_ROOT=/var/lib/gwiriek/media` et `GWIRIEK_STATIC_ROOT=/var/lib/gwiriek/static`.
Limitez l'accès au port 8000 au proxy (pare-feu). Exemple de Caddyfile :

```caddyfile
epi.example.org {
    reverse_proxy 10.0.0.42:8000
}
```

Sauvegardez la base et `GWIRIEK_MEDIA_ROOT` ; `gwiriek export --archive` donne en plus une copie
lisible de tout le contenu.

## Ligne de commande

```bash
uv run gwiriek --help
uv run gwiriek articles list --status in_service --json
uv run gwiriek articles show DEMO-H01          # id, marquage interne ou n° de série
uv run gwiriek articles add --model 1 --serial 24F0001111 --manufactured 2024-06-01
uv run gwiriek articles status DEMO-H01 quarantine --reason "Chute"
uv run gwiriek articles assign DEMO-H01 --person 2      # ou --site NOM, ou --stock [LIEU]
uv run gwiriek due --within 90
uv run gwiriek inspectors add --person 1 --authorized-on 2026-01-15 --reference "HAB-2026-01" \
    --valid-until 2028-01-14 --all-families
uv run gwiriek inspectors add --name "Erwan Morvan" --organisation "Bureau de vérification" \
    --authorized-on 2026-03-01 --reference "Contrat VGP" --family harness --family rope
uv run gwiriek inspectors export > verificateurs.csv
uv run gwiriek inspections add DEMO-H02 --inspector 1 --decision valid \
    --point 1=ok --point 2=ok --point 3=ok --point 4=ok --point 5=ok --point 6=ok \
    --point "Test de fonctionnement des boucles de réglage=ok"
uv run gwiriek inspections add DEMO-R02 --inspector 2 --decision quarantine --comment "Gaine usée" \
    --point 1=ok --point 2=nok --point 3=ok --point 4=ok \
    --report-received 2026-11-20 --archive-location "Classeur VGP 2026"
uv run gwiriek inspections list --item DEMO-H02 --since 2026-01-01
uv run gwiriek register --format pdf -o registre.pdf
uv run gwiriek register --since 2026-01-01 --until 2026-03-31 > campagne-t1.csv
uv run gwiriek import --template > parc.csv
uv run gwiriek import parc.csv --dry-run
uv run gwiriek export --archive -o gwiriek-export.zip
uv run gwiriek labels --base-url https://epi.example.org -o etiquettes.pdf
uv run gwiriek notify --within 30
uv run gwiriek catalog models --family rope
uv run gwiriek catalog add-model --manufacturer Petzl --name "AVAO BOD FAST" \
    --family harness --standard "EN 361" --lifetime-months 120
uv run gwiriek people list
```

| Commande | Rôle |
|---|---|
| `articles list` | lister, filtrer par statut, famille, texte ou personne |
| `articles show` | fiche de vie : dates, fin de vie, affectations, historique des statuts |
| `articles add` | enregistrer un article |
| `articles status` | changer le statut (motif obligatoire pour quarantaine et rebut) |
| `articles assign` | affecter à une personne, un chantier ou au stock |
| `due` | fins de vie et vérifications dépassées ou proches, fins de vie à déterminer ; `--inspections-only` |
| `inspectors list`, `show`, `add` | vérificateurs et leur habilitation |
| `inspectors export` | liste des personnes qualifiées en CSV (R4323-100), ou JSON avec `--json` |
| `inspections add` | enregistrer une vérification (`--point POINT=ok\|nok\|na`, par texte ou numéro) |
| `inspections list`, `show` | historique des vérifications, filtrable par article, date, vérificateur |
| `register` | registre de sécurité en CSV (défaut) ou PDF (`--format pdf -o FICHIER`), JSON avec `--json` |
| `import` | importer des articles depuis un CSV (`--dry-run`, `--skip-existing`, `--template`) |
| `labels` | étiquettes QR des articles en PDF (`--item`, `--skip`, `--base-url`) |
| `export` | export complet en JSON, ou en ZIP avec les fichiers (`--archive -o FICHIER`) |
| `notify` | envoyer le récapitulatif des échéances par e-mail |
| `catalog manufacturers`, `models`, `show` | lire le catalogue |
| `catalog add-manufacturer`, `add-model` | compléter le catalogue |
| `people list`, `people add` | personnes |
| `mcp` | serveur MCP sur stdio |
| `manage` | commande de gestion Django |

`articles` a pour alias `items`, `register` a pour alias `registre`. Les références ambiguës se préfixent par `id:`, `label:` ou
`serial:`. Les écritures sont attribuées à `cli:<utilisateur>` dans le journal d'audit ;
`--actor` change ce nom.

Sortie lisible par défaut ; `--json` écrit du JSON sur la sortie standard et, en cas d'erreur,
un objet `{"error": {...}}` sur la sortie d'erreur.

| Code de retour | Signification |
|---|---|
| 0 | succès |
| 1 | erreur métier : introuvable, donnée invalide, opération interdite |
| 2 | erreur d'utilisation (arguments) |
| 3 | `due --check` : au moins un article dépassé ou à échéance, fin de vie ou vérification |

## Serveur MCP

`gwiriek mcp` lance un serveur [MCP](https://modelcontextprotocol.io) sur le transport stdio,
construit avec le SDK Python officiel.

| Outil | Rôle |
|---|---|
| `search_items` | rechercher des articles (texte, statuts, famille, personne) |
| `get_item` | fiche de vie complète d'un article |
| `list_due_items` | fins de vie et vérifications dépassées ou proches, fins de vie indéterminées |
| `list_inspections_due` | vérifications en retard ou à échéance |
| `list_inspectors` | vérificateurs, habilitation et périmètre |
| `get_inspection_history` | vérifications d'un article |
| `import_items_csv` | importer des articles depuis un texte CSV, essai à blanc par défaut |
| `get_safety_register` | registre de sécurité (JSON) : fiches de vie et vérifications |
| `list_manufacturers` | fabricants |
| `search_product_models` | rechercher dans le catalogue |
| `get_product_model` | modèle : durées de vie et source, notices, points de contrôle |
| `list_people` | personnes |
| `create_item` | enregistrer un article |
| `record_inspection` | enregistrer une vérification et appliquer sa décision au statut |
| `change_item_status` | changer le statut d'un article, motif obligatoire |
| `assign_item` | affecter un article à une personne, un chantier ou au stock |

Les écritures sont attribuées à `mcp` dans le journal d'audit. `record_inspection` ne joint pas
de fichier : pour un vérificateur externe, donnez la date de réception et le lieu d'archivage du
rapport, ou joignez-le depuis l'admin.

Aucun outil ne supprime de données. Les erreurs métier reviennent comme erreurs d'outil
(`isError: true`) avec un message lisible par le modèle.

Exemple de configuration pour un client MCP qui lance des serveurs stdio (la clé
`mcpServers` est la plus répandue ; adaptez au format de votre client) :

```json
{
  "mcpServers": {
    "gwiriek": {
      "command": "uv",
      "args": ["run", "--directory", "/chemin/vers/gwiriek", "gwiriek", "mcp"],
      "env": {
        "GWIRIEK_DATABASE_URL": "sqlite:////chemin/vers/gwiriek/db.sqlite3"
      }
    }
  }
}
```

Passez la base de données explicitement dans `env` : les clients ne transmettent en général
pas votre environnement au processus qu'ils lancent.

> **Sécurité** : le transport stdio donne à quiconque lance le processus un accès complet à la
> base, en lecture et en écriture (sans suppression). Ne le branchez qu'à des clients de confiance, sur la
> machine qui héberge la base. Un transport HTTP avec authentification est prévu pour un
> accès distant.

## Fin de vie calculée

Pour chaque durée fournie par le fabricant :

- **fabrication** : date de fabrication + durée de vie maximale ;
- **stockage** : date de fabrication + durée maximale de stockage, si l'article n'est pas
  encore en service ou a été mis en service après cette date ;
- **utilisation** : date de mise en service + durée maximale d'utilisation.

La fin de vie est la plus proche de ces dates. Les cas sans durée ou sans date sont explicites :
`unlimited` (illimitée selon le fabricant), `undefined` (aucune durée au catalogue), `pending`
(démarre à la mise en service), `unknown` (dates manquantes), `partial` (calculée avec une
partie des données : la fin de vie réelle peut être plus tôt). La date d'achat ne remplace
jamais la date de fabrication. Un article qui a dépassé sa fin de vie ne peut plus être mis en
utilisation ni remis en dotation.

**Ces résultats sont indicatifs et toujours à confirmer selon la notice du fabricant.** Les
durées de vie des données de démonstration citent leur source et sont données à titre
indicatif.

## Vérifications périodiques

Les EPI contre les chutes de hauteur, en service ou en stock, doivent avoir été vérifiés depuis
moins de 12 mois (R4323-99, arrêté du 19 mars 1993) par une personne qualifiée (R4323-100).

**Vérificateurs.** Un vérificateur interne est une personne de l'entreprise ; un externe a un
nom et un organisme. Il ne peut enregistrer une vérification que s'il est actif, que son
habilitation écrite (référence ou document) a commencé et n'a pas expiré, le jour de la
vérification comme le jour de l'enregistrement, et que la famille de l'article est dans son
périmètre. On désactive un vérificateur, on ne le supprime pas.

**Saisie.** Depuis la fiche d'un article dans l'admin (« Enregistrer une vérification »), la
CLI ou l'outil MCP `record_inspection` :

- chaque point de contrôle du modèle reçoit un résultat : conforme, non conforme ou sans objet ;
  les points et le vérificateur sont figés dans l'enregistrement ;
- un point non conforme n'autorise que la quarantaine ou le rebut ; un article qui a dépassé sa
  fin de vie aussi ;
- un commentaire est obligatoire sauf pour la décision « valide », et quand le modèle n'a pas
  de points de contrôle ;
- pour un vérificateur externe, le rapport est joint, ou sa date de réception et son lieu
  d'archivage sont indiqués (R4323-102) ;
- un article rebuté n'est plus vérifié ; une vérification ne peut pas être antérieure à la
  précédente.

**Décision et statut.** Le statut est mis à jour et inscrit au journal d'audit : valide laisse un
article en stock ou en service, remet en service un article à surveiller, et sort de quarantaine
vers le service s'il est encore affecté à une personne ou un chantier, vers le stock sinon ; à
surveiller → `watch` ; quarantaine → `quarantine` ; rebut → `retired`.

**Prochaine échéance.** Date de vérification + intervalle du modèle (12 mois au plus), plus tôt
si le vérificateur le demande, jamais après la fin de vie ; aucune après un rebut.

**Article jamais vérifié.** L'échéance part de la plus ancienne des dates de mise en service et
d'achat ; sans aucune des deux, la vérification est due immédiatement.

Une vérification enregistrée n'est pas modifiable : on corrige par une nouvelle vérification.

## Registre de sécurité

Le registre de sécurité (R4323-101 et 102) rassemble les fiches de vie des articles : les
champs d'identification du guide Copalme (§8.3), les dates, la fin de vie indicative, les
affectations, l'historique des statuts et les vérifications périodiques avec le vérificateur,
la décision, les points non conformes, les observations, la prochaine échéance et le rapport.

- **PDF** : une page de garde (entreprise, date d'édition, périmètre, sommaire), puis une fiche
  de vie par page ; à imprimer ou à archiver tel quel.
- **CSV** : une ligne par vérification, une seule pour un article jamais vérifié ; séparateur
  point-virgule, dates ISO, décimales selon la langue.
- **JSON** : `gwiriek register --json` ou l'outil MCP `get_safety_register`.

Depuis l'admin : actions « Exporter le registre de sécurité (PDF / CSV) » sur les articles
sélectionnés, et bouton « Télécharger la fiche de vie (PDF) » sur la fiche d'un article. Depuis
la CLI : `gwiriek register`, filtrable par article (`--item`), famille (`--family`) ou
campagne (`--since`, `--until` : seuls les articles vérifiés dans la période, avec ces
vérifications).

Les articles rebutés restent dans le registre 5 ans après leur mise au rebut (D4711-3, guide
Copalme) ; `--all-retired` les garde tous, et un article demandé explicitement apparaît
toujours. L'entreprise utilisatrice (champ 12 du guide) vient de `GWIRIEK_COMPANY_NAME` et
`GWIRIEK_COMPANY_DETAILS`.

Pour chaque vérification, le registre indique l'identité et l'habilitation du vérificateur
figées au moment de l'enregistrement, qui a saisi la vérification et quand, et où se trouve le
rapport. Une vérification saisie sur les [pages terrain](#pages-terrain-et-étiquettes-qr) porte
la signature tracée par le vérificateur (champ 10 du guide Copalme) : elle apparaît dans la
fiche de vie PDF, et la colonne « Signée par le vérificateur » du CSV l'indique. Une
vérification saisie dans l'admin, la CLI ou par MCP n'est pas signée.

## Pages terrain et étiquettes QR

Les pages terrain, sous `/field/`, sont faites pour le téléphone. Elles demandent un compte de
l'admin (compte « équipe »).

- **Étiquettes** : action « Imprimer les étiquettes QR (PDF) » sur les articles sélectionnés
  dans l'admin, ou `gwiriek labels -o etiquettes.pdf` (tous les articles non rebutés, ou
  `--item` répété). Planches A4 de 3 x 7 étiquettes de 70 x 42,4 mm ; `--skip N` laisse vides
  les N premières d'une planche entamée. Le QR code contient l'adresse de la fiche terrain de
  l'article sur l'instance : `GWIRIEK_BASE_URL` (par exemple `https://epi.example.org`) ; sans
  elle, l'admin prend l'adresse par laquelle on l'atteint et la CLI demande `--base-url`.
- **Fiche** : scanner l'étiquette avec l'appareil photo ouvre la fiche (statut, prochaine
  vérification, fin de vie indicative, affectation, dernières vérifications). `/field/` permet
  aussi de chercher par marquage interne ou n° de série. Dans Chrome (et l'application installée
  depuis Chrome), le bouton « Scanner une étiquette » lit le QR code ou le code-barres du n° de
  série dans la page, y compris hors ligne ; zoom et lampe apparaissent si le téléphone les
  propose. Les codes gravés dans le métal (Data Matrix Petzl, par exemple) ne sont en général
  pas lus : tapez le n° de série.
- **Vérification** : points de contrôle du modèle, décision, commentaire, et signature tracée
  au doigt, obligatoire sur cette page. Les règles sont celles de l'admin et de la CLI. Le
  vérificateur choisi est retenu pour l'article suivant ; la saisie est inscrite au nom
  `field:<utilisateur>`.

### Application installée et hors ligne

Les pages terrain s'installent comme une application : menu du navigateur, « Installer » ou
« Ajouter à l'écran d'accueil ». Le navigateur ne le permet qu'en HTTPS (ou sur `localhost`) ;
en HTTP sur le réseau local, les pages fonctionnent mais seulement en ligne.

- **Préparer le hors ligne** (page d'accueil terrain) télécharge sur le téléphone la fiche et le
  formulaire de chaque article non rebuté. Les pages ouvertes en ligne sont aussi gardées. Sans
  réseau, la recherche par marquage, n° de série ou adresse d'étiquette se fait sur ces pages.
- **Vérification sans réseau** : elle est gardée sur le téléphone, signature comprise, et
  envoyée au retour du réseau (à chaque page ouverte, toutes les minutes, ou avec « Envoyer
  maintenant »). Chaque saisie porte un identifiant : envoyée deux fois, elle n'est enregistrée
  qu'une fois. Le serveur applique les règles habituelles ; une vérification refusée reste
  affichée avec la raison, jusqu'à ce qu'on l'abandonne.
- **Fin de session** : les pages gardées sont effacées du téléphone quand la session a pris fin ;
  les vérifications en attente restent et partent après reconnexion, au nom du compte connecté.

## Import CSV

Pour reprendre un parc suivi dans un tableur : une ligne par article, enregistrée en CSV
(« CSV séparateur point-virgule » dans un tableur en français convient). `gwiriek import
--template` donne la ligne d'en-tête ; vos propres en-têtes français courants sont aussi
reconnus, sans tenir compte des majuscules ni des accents.

| Colonne | En-têtes reconnus aussi | Contenu |
|---|---|---|
| `manufacturer` | fabricant, marque | **obligatoire** |
| `model` | modèle, produit | **obligatoire** |
| `family` | famille, type | obligatoire pour un modèle absent du catalogue : harnais, longe, connecteur, descendeur, bloqueur, antichute, corde, casque, absorbeur, autre |
| `serial_number`, `lot_number` | n° de série, n° de lot | l'un des deux |
| `label` | marquage, marquage interne | marquage de l'entreprise |
| `manufactured_on`, `purchased_on`, `in_service_on` | date de fabrication, date d'achat, date de mise en service | `2024-06-01`, `01/06/2024` ou `06/2024` |
| `status` | statut | en stock (défaut), en service, à surveiller, quarantaine, rebuté |
| `retired_on`, `reason` | date de rebut, motif | pour un article rebuté |
| `rope_diameter_mm`, `rope_length_m`, `rope_type`, `rope_terminations` | diamètre, longueur, type de corde, terminaisons | cordes ; `10,5`, `60 m`, `A` |
| `person` ou `site` | personne, attributaire, chantier | affectation actuelle (« Prénom Nom ») |
| `notes` | remarques, observations | texte libre |

Le séparateur (`;`, `,` ou tabulation) et l'encodage (UTF-8 ou Windows-1252) sont détectés ;
les colonnes inconnues sont ignorées et signalées.

Chaque ligne passe par les mêmes règles que la saisie : un article en service doit avoir une
date de mise en service, un article qui a dépassé sa fin de vie ne peut pas être en service,
etc. **L'import est tout ou rien** : si une ligne est refusée, rien n'est enregistré et le
rapport donne chaque erreur avec sa ligne et sa colonne. `--dry-run` vérifie sans rien
enregistrer ; `--skip-existing` ignore les articles déjà présents (même modèle et même n° de
série, ou même marquage).

Les fabricants, modèles et personnes absents sont créés et listés dans le rapport. Les modèles
créés ainsi n'ont pas de durée de vie : complétez-les dans le catalogue, sinon leur fin de vie
reste « à déterminer ».

L'historique des vérifications n'est pas importé : un article importé compte comme jamais
vérifié (échéance à partir de sa date de mise en service ou d'achat). Enregistrez sa dernière
vérification pour repartir de la bonne date.

Dans l'admin : bouton « Importer un CSV » sur la liste des articles, avec essai à blanc coché
par défaut.

## Export complet

Vos données vous appartiennent : `gwiriek export` écrit tout le contenu de l'instance dans un
document JSON documenté et versionné (`"format": "gwiriek-export"`, `"format_version": 1`) :
normes, fabricants, modèles, personnes, vérificateurs, et articles avec leur journal des
statuts, leurs affectations, leurs vérifications et leurs pièces jointes. Les enregistrements
gardent leurs identifiants, et les références entre eux utilisent ces identifiants. Les champs
calculés (fin de vie, échéances, qualification) décrivent la situation au moment de l'export.

`gwiriek export --archive -o export.zip` produit une archive avec `export.json` et tous les
fichiers (pièces jointes, rapports de vérification, habilitations) sous `files/`. Les fichiers
référencés mais absents du stockage sont signalés et listés dans `missing-files.txt`.

Dans l'admin, les superutilisateurs ont un lien « Exporter toutes les données » dans l'en-tête,
qui télécharge l'archive. Les comptes de l'admin et le journal des récapitulatifs par e-mail ne
sont pas exportés.

## Alertes par e-mail

`gwiriek notify` envoie aux adresses de `GWIRIEK_ALERT_RECIPIENTS` le récapitulatif des articles
en retard ou à échéance (30 jours par défaut, `--within`), stock compris. Rien n'est envoyé
quand rien n'est dû, ni quand le même récapitulatif a déjà été envoyé le jour même, sauf avec
`--force`. Les envois sont tracés dans l'admin (« Récapitulatifs par e-mail »).

Exemple de tâche cron, chaque jour ouvré à 7 h :

```cron
0 7 * * 1-5  cd /opt/gwiriek && uv run --env-file .env gwiriek notify
```

Exemple de timer systemd, `/etc/systemd/system/gwiriek-notify.service` :

```ini
[Unit]
Description=Gwiriek: e-mail digest of PPE deadlines

[Service]
Type=oneshot
User=gwiriek
WorkingDirectory=/opt/gwiriek
EnvironmentFile=/opt/gwiriek/.env
ExecStart=/usr/local/bin/uv run gwiriek notify
```

et `/etc/systemd/system/gwiriek-notify.timer` :

```ini
[Unit]
Description=Daily Gwiriek digest

[Timer]
OnCalendar=Mon..Fri 07:00
Persistent=true

[Install]
WantedBy=timers.target
```

Activation : `systemctl enable --now gwiriek-notify.timer`.

## Développement

```bash
uv run pytest                         # tests (services, CLI, MCP, admin)
uv run ruff check . && uv run ruff format --check .
uv run mypy .
uv run pydoclint gwiriek
uv run python manage.py makemigrations --check
```

L'architecture, les conventions et les règles pour contribuer sont dans
[`AGENTS.md`](AGENTS.md) ; les choix structurants dans [`docs/decisions.md`](docs/decisions.md).

## Licence

[AGPL-3.0](LICENSE)
