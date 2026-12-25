# VisuelBot

Bot Telegram qui cherche les **affiches / visuels en 4K et 1080p** d'animes, séries et films,
te laisse choisir par numéro (1-2-3…), puis les publie dans ton canal avec une **fiche en français**.

```
/visuel Ranma 1/2          (ou écris simplement le titre)
  1. Quelle œuvre ?        → boutons 1 2 3 …
  2. Quel visuel ?         → planche numérotée + boutons 1 2 3 … · pages · filtres 4K / 1080p
  3. Où l'envoyer ?        → 📢 canal · 📩 ici
```

Résultat publié (comme ta capture) : **l'affiche avec le titre en légende**, puis un 2ᵉ message
avec la fiche (titres, format, origine, diffusion, genres, thèmes, studio, streaming, site officiel,
groupe, synopsis) et l'aperçu de lien.

## Sources de données
| Quoi | D'où | Clé |
|---|---|---|
| Fiche (titres, genres, studio, dates, streaming…) | **AniList** | aucune |
| Visuels haute résolution, titre et synopsis français | **TMDB** | gratuite : <https://www.themoviedb.org/settings/api> |

> Nautiljon n'a pas d'API publique : la fiche reprend son **format**, mais les données viennent
> d'AniList/TMDB. Les genres/thèmes sont traduits en français ; un terme non traduit reste en anglais.

## Qualité : ce que veulent dire « 4K » et « 1080p »
Classement au **mégapixel** (pour traiter pareil affiches et fonds) :
**4K ≥ 5 Mpx** (ex. 2000×3000, 3840×2160) · **1080p ≥ 1,8 Mpx** (ex. 1920×1080, 1400×2100).
Si rien ne correspond, le bot propose la qualité du dessous **et le dit**.

⚠️ Telegram réduit les *photos* à ~2560 px. Pour garder la vraie 4K : ⚙️ Options → **Fichier d'origine : Oui**
(le bot envoie aussi l'image non compressée en document).

## Options (par utilisateur, ⚙️ Options)
Qualité · Type (affiches / fonds / les deux) · Langue du visuel · **Style d'affiche** (Classique / Compact / Aéré) · **Tag VOSTFR** (oui/non) · Choix (je choisis / auto) · Fiche · Fichier d'origine.

## Installation
```bash
cp .env.example .env     # remplis API_ID, API_HASH, BOT_TOKEN, OWNER_ID, TMDB_API_KEY
pip install -r requirements.txt
python main.py
```
Ou `docker compose up -d --build`. Sur **Google Colab** : colle `colab_launcher.py` dans une cellule.

Canal : ajoute le bot comme admin (« Publier des messages »), puis `/admin` → 📢 Canaux → ➕ Ajouter.

## Commandes
`/visuel` `/poster` `/affiche` `/v` · `/start` · `/admin` · `/stats` · `/ban` `/unban` `/allow` `/disallow`
`/addadmin` `/rmadmin` · `/broadcast` · `/cancel`

## Tests
`python -m unittest discover -s tests -t .` — testent la logique (classement 4K/1080p, fiche, AniList/TMDB
simulés, publication avec retour arrière, images). Aucun test ne touche le réseau.

## Hashtag de plateforme (styles Compact / Aéré)
Ordre de priorité : `#New_Crunchyroll` > `#New_Netflix` > `#AMZN` > `#AnimesDigitalNetwork`.
Plateforme inconnue = pas de hashtag. Pour en ajouter : une ligne dans `PLATFORM_TAGS` (`services/infocard.py`).

## Si les visuels ne sont pas les bons
Le panneau indique la source (« Source : TMDB « Ranma ½ » (2024) · 1/2 »). Le bot départage un remake et
l'ancienne version du même nom grâce à l'année ; si ça tombe quand même sur la mauvaise, le bouton
**🔄 Ce ne sont pas les bons visuels ?** passe à la correspondance suivante.
