# RTE Tempo

Cette extension vous permet d'obtenir les infos [Tempo](https://www.services-rte.com/fr/visualisez-les-donnees-publiees-par-rte/calendrier-des-offres-de-fourniture-de-type-tempo.html) directement depuis RTE.

Elle intègre dans Home Assistant plusieurs éléments:

* un calendrier sur un an (avec la possibilité de passer les évènements en heures réèlles)
* des capteurs de la couleur actuelle et celle du lendemain en texte et en emoji
* des capteurs comptants les jours passés et futurs de chaque couleurs
* des capteurs permettant de connaître la date et l'heure (et donc le temps restant) du prochain changement de couleur mais aussi du cycle en cours
* des capteurs liés aux heures creuses pour faciliter les automatisations
* des capteurs indiquant combien de jours rouges (minimum et maximum) restent à annoncer d'ici la fin du mois (voir ci-dessous)
* des capteurs binaires du signal « jour PP » de demain et d'après-demain, qui annoncent les jours rouges jusqu'à deux jours à l'avance (optionnel, voir [Signal PP](#signal-pp-jours-rouges-à-j-2))

### Plafonds mensuels des jours rouges

Depuis le 1er novembre 2026 ([délibération CRE n°2026-189](https://www.cre.fr/fileadmin/Documents/Deliberations/2026/261021_2026-189_algorithme_de_tirage_jours_Tempo.pdf)), RTE tire les jours rouges avec la méthode des jours de pointe (PP) du mécanisme de capacité. Le nombre **cumulé** de jours rouges à la fin de chaque mois doit rester dans un tunnel :

| Fin du mois | Min | Courbe guide | Max |
|-------------|-----|--------------|-----|
| Novembre    | 0   | 1            | 3   |
| Décembre    | 6   | 6            | 6   |
| Janvier     | 13  | 16           | 19  |
| Février     | 20  | 21           | 22  |
| Mars        | 22  | 22           | 22  |

Les 24 et 31 décembre ne peuvent plus être rouges (en plus des week-ends et jours fériés).

Deux capteurs en découlent :

* `Mois Jours Rouge restants (maximum)` : nombre maximum de jours rouges pouvant encore être tirés ce mois-ci (borne max moins les rouges déjà placés, limitée au nombre de jours éligibles restants dans le mois).
* `Mois Jours Rouge restants (minimum)` : nombre minimum de jours rouges devant encore être tirés ce mois-ci pour respecter la borne min.

Ces deux valeurs forment une fourchette et **ne s'additionnent pas** : avec 7 au minimum et 13 au maximum, il reste entre 7 et 13 jours rouges à annoncer dans le mois. Un jour rouge déjà annoncé pour le lendemain n'est plus compté dans cette fourchette.

L'attribut `explication` résume la situation en une phrase (par exemple « Entre 7 et 13 jours rouges encore à annoncer d'ici le 31 janvier »). Les autres attributs exposent la fin du mois, les bornes cumulées, la courbe guide, le cumul de jours rouges déjà placés et le nombre de jours éligibles restants. En dehors de la période novembre-mars, ils valent `0`. Tant que l'API RTE n'a renvoyé aucune donnée (par exemple au démarrage de Home Assistant), ils sont indisponibles.

Le minimum peut dépasser le maximum lorsque le minimum du mois ne peut plus être atteint faute de jours éligibles restants (par exemple le 30 décembre avec 4 jours rouges placés : minimum 2, maximum 0).

### Exemples

[Service et Capteurs](https://github.com/hekmon/rtetempo/raw/v1.3.2/res/rtetempo_svc.png) & [Calendrier](https://github.com/hekmon/rtetempo/raw/v1.3.2/res/rtetempo_calendar.png)

## Installation

Certaines capteurs sont de type `enum` afin de faciliter leur utilisation dans des automatisations. Cette fonctionnalitée de Home Assistant ayant été introduite à la version `2023.1.0`, assurez-vous de ne pas avoir un Home Assistant plus ancien avant l'installation de cette intégration.

### Créer une application d'accès à l'API de RTE

Les données sont récupérées directement depuis l'[API de RTE](https://data.rte-france.com/) et son accès nécessite la création d'une application afin d'obtenir des jetons d'authentification.

Voici comment faire :

* [Créez un compte](https://data.rte-france.com/create_account) sur la plateforme.
* Recherchez `Tempo Like Supply Contract` dans le catalogue d'API (présent dans la catégorie [Consommation](https://data.rte-france.com/catalog/consumption)) et cliquez sur `Découvrir l'API`.
* Une fois sur [la page de l'API Tempo](https://data.rte-france.com/catalog/-/api/consumption/Tempo-Like-Supply-Contract/v1.1), sélectionnez `Abonnez-vous à l'API` et créez une application (ou sélectionnez une existante que vous utilisez déjà pour votre Home Assistant).
* Optionnel : abonnez la même application à l'API [`Signal`](https://data.rte-france.com/catalog/-/api/market/Signal/v2.0) (catégorie Marché) pour obtenir les capteurs du signal PP.
* Une fois l'application créée et l'API Tempo associée, récupérez les informations d'authentification de votre [application](https://data.rte-france.com/group/guest/apps): `ID Client` et `ID Secret`.

### Installation de l'intégration dans Home Assistant

#### Avec HACS

[![Ouvre votre instance Home Assistant et ajoute un dépôt dans la boutique communautaire Home Assistant.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=hekmon&repository=rtetempo&category=integration)

Plus d'informations sur HACS [ici](https://hacs.xyz/).

#### Manuellement

Téléchargez l'intégration depuis la page des [releases](https://github.com/hekmon/rtetempo/releases) et décompressez le dossier `custom_components/rtetempo` dans votre dossier de configuration de Home Assistant. Vous devez obtenir: `/chemin/vers/dossier/de/configuration/homeassistant/custom_components/rtetempo` si votre fichier de configuration se trouve dans `/chemin/vers/dossier/de/configuration/homeassistant/configuration.yaml`.

Redémarrez votre Home Assistant.

### Configuration de l'intégration

Une fois l'intégration installée, rendez-vous dans la page des intégrations d'home assistant et recherchez `RTE Tempo`. L'assistant d'installation vous demandera l'`ID Client` et l'`ID Secret` de votre application précédemment créée.

## Signal PP (jours rouges à J-2)

Depuis le 1er novembre 2026 ([délibération CRE n°2026-189](https://www.cre.fr/fileadmin/Documents/Deliberations/2026/261021_2026-189_algorithme_de_tirage_jours_Tempo.pdf)), les jours rouges Tempo sont les jours PP (périodes de pointe) du mécanisme de capacité, sauf alerte Ecowatt orange ou rouge déclenchée après 10h30 la veille. RTE [signale un jour PP](https://services-rte.fr/sites/services-rte/home/publique/visualisez-les-donnees-publiees/signaux-pp.html) dès J-2 à 12h quand sa prévision le permet, sinon à J-1 à 9h30 (un jour non PP à J-1 à 19h) : un jour avant la couleur Tempo.

Si l'application RTE est abonnée à l'API `Signal`, deux capteurs binaires sont disponibles :

* `Jour PP demain`
* `Jour PP après-demain`

Ils valent `on` (jour PP), `off` (jour non PP) ou `inconnu` tant que RTE n'a pas signalé le jour. Les attributs donnent la date concernée (jour calendaire) et la date de publication du signal. Sans abonnement, ils restent indisponibles et le reste de l'intégration fonctionne normalement.

## Exemples de cartes (lovelace)

* Couleur du jour et du lendemain ([rendu 1](https://github.com/hekmon/rtetempo/raw/v1.3.2/res/lovelace_colors_1.png) [rendu 2](https://github.com/hekmon/rtetempo/raw/v1.3.2/res/lovelace_colors_2.png), [code](https://github.com/hekmon/rtetempo/blob/v1.3.2/res/tempo.yaml))
* Nombre de jours restants sur le cycle ([rendu](https://github.com/hekmon/rtetempo/raw/v1.3.2/res/lovelace_cycle.png), [code](https://github.com/hekmon/rtetempo/blob/v1.3.2/res/tempo_cycle.yaml))
* Affichage dynamiques des prix ([rendu](https://github.com/hekmon/rtetempo/raw/main/res/tempo_prices.png), [code](https://github.com/hekmon/rtetempo/blob/main/res/tempo_prices.yaml), [input numbers](https://gist.github.com/hekmon/33cba41728bfe2e4e522851da052f91f), [template sensors](https://gist.github.com/hekmon/c2f64f22f58b92eae007797eb1a2732e))

## Réalisations de la communauté

Des exemples de surcouches d'affichage créées par les utilisateurs (Mushroom et autres) sont disponibles dans le fichier [docs/realisations.md](docs/realisations.md).

## Dashboard Énergie aux couleurs Tempo

Si vous souhaitez avoir les couleurs de votre dashboard énergie correspondant aux couleurs tempo, rendez-vous [ici](https://github.com/hekmon/hatempotheme).
