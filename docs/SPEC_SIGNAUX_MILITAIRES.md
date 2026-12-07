# IQScope — Spécification des signaux radio militaires

Statut : exigences proposées, 4 décembre 2026. Ce document complète le plan technique. Il ne garantit ni l'identification d'un émetteur militaire ni la lecture d'un contenu. Périmètre : réception et analyse IQ, en fichier ou SDR, selon les capacités de la source.

## Objectif et principes

Découvrir les émissions, présenter des hypothèses de modulation et, quand les preuves et les spécifications disponibles le permettent, identifier une forme d'onde et extraire des données. Le parcours ordinaire reste automatique ; un mode expert peut imposer une hypothèse. Une modulation n'est ni un protocole, ni un système militaire, ni une preuve d'origine.

Pour chaque résultat, distinguer détection, caractéristiques mesurées, modulation candidate, synchronisation, bits candidats, forme d'onde candidate, trame validée et interprétation. Conserver les hypothèses concurrentes et permettre « inconnu ». Un score heuristique n'est pas une probabilité ; un CRC n'authentifie pas l'émetteur. Une constellation seule ne prouve ni STANAG, ni origine militaire.

## Périmètre des capacités visées

| Famille | Exigence cible | État indicatif dans le dépôt |
|---|---|---|
| AM, FM, BLU/SSB, CW/OOK | Détection et essai de démodulation audio ; bandes latérales USB et LSB distinctes ; CW avec hypothèses de vitesse | AM, FM et CW existent sous conditions ; écoutes BLU candidates USB/LSB, réglage de porteuse estimé. Voir SSB.md pour les limites. |
| FSK, MFSK, MSK, GMSK | Estimer nombre de tons, déviation, cadence et incertitudes ; récupérer des symboles lorsqu'un profil est suffisamment déterminé | Des chaînes FSK/GMSK spécialisées existent ; la couverture générale de toutes les variantes reste à construire. |
| BPSK, QPSK, 8-PSK | Essais automatiques, constellation, synchronisation, symboles et bits candidats ; gérer les ambiguïtés de rotation/conjugaison/mapping | Des essais PSK existent ; 8-PSK rectangulaire limitée, RRC 8-PSK non validée. Voir PSK.md. |
| QAM | Étendre les essais aux ordres de constellation pertinents, distinguer EVM, mapping et validation | 16-QAM candidate existe ; les autres ordres exigent leurs propres essais. Voir QAM16.md. |
| OFDM | Détecter la structure multporteuse, estimer des paramètres et comparer des hypothèses | Indices de répétition compatibles avec un préfixe cyclique déjà disponibles ; aucun protocole ne découle de cet indice seul. |
| FHSS et DSSS | Étudier respectivement trajectoires temps-fréquence et indices d'étalement direct | Analyse avancée à développer ; ce ne sont pas des modulations ou des protocoles à elles seules. |

Les capacités réelles et leurs limites sont celles documentées par le README et les tests à la version analysée. Cette table décrit des objectifs, pas une promesse de couverture universelle.

## Formes d'onde et systèmes à étudier

| Profil | Cible | Niveau initial demandé |
|---|---|---|
| STANAG 4285 | Forme d'onde modem HF à porteuse unique, basée sur PSK | Détection candidate, puis synchronisation, démodulation et décodage de profils documentés, après validation sur références. |
| STANAG 4539 / MIL-STD-188-110 | Profils modem HF ; les modes et paramètres varient selon le profil, l'édition et l'annexe | Catalogue versionné, essais ciblés PSK/QAM et décodage par profil effectivement documenté. |
| SINCGARS | Système de communications tactiques VHF, comprenant des modes à saut de fréquence | Étude d'indices observables et classification prudente ; le saut seul n'identifie pas le système. |
| HAVE QUICK | Système de communications UHF aéronautiques avec modes à saut de fréquence | Même exigence d'analyse prudente, sans revendication d'identification par simple présence de sauts. |
| Link 11 | Famille de liaisons tactiques de données, avec variantes | Étudier séparément les variantes documentées et leurs preuves distinctives. |

Un nom de profil n'apparaît comme identification que si des signatures discriminantes indépendantes sont définies et vérifiées. Sinon afficher « compatible avec », les alternatives et les limites. Ne pas déduire le pays, l'unité, le matériel ou la nature militaire d'une modulation, d'une fréquence ou d'un saut.

## Exigences fonctionnelles et critères d'acceptation

- **MIL-01 — Inventaire** : chaque profil indique famille, variantes, sources et édition, capacités réelles (détection, démodulation, trame, interprétation), statut et limites. Un profil non développé ne figure pas comme décodeur opérationnel.
- **MIL-02 — Analyse automatique** : à partir d'un fichier IQ et des métadonnées indispensables, lancer des essais bornés sans réglage DSP obligatoire. Les essais non exécutés et les limites de budget sont rapportés.
- **MIL-03 — Indices mesurés** : fournir intervalle d'échantillons, fréquence relative ou absolue si connue, bande, durée, cadence et mesures de qualité avec méthode et incertitude lorsque disponibles. Ne pas inventer d'unités calibrées ou de fréquence RF.
- **MIL-04 — Résultats concurrents** : présenter modulation, forme d'onde et système comme niveaux distincts ; inclure preuves, contradictions, alternatives, paramètres testés et raison de l'abstention. Du bruit, un signal ambigu ou incomplet peut rester inconnu.
- **MIL-05 — Démodulation** : exporter, si disponibles, audio candidat, symboles et bits avec convention, synchronisation, mapping, ambiguïtés, plages sources et avertissement en l'absence de validation. Les bits candidats ne sont pas un message décodé.
- **MIL-06 — Profil HF** : chaque mode STANAG/MIL-STD implémenté doit préciser version, paramètres, acquisition, séquence effective de synchronisation, désentrelacement/FEC et contrôle d'intégrité propres au profil. Marquer chaque étape vérifiée ou non ; ne pas supposer qu'un CRC existe.
- **MIL-07 — Sauts et étalement** : caractériser les observations dans la bande et la fenêtre disponibles, avec continuité, durée, couverture et segments non observés. Ne pas reconstruire une séquence de sauts ou conclure à DSSS sans preuves suffisantes.
- **MIL-08 — Interface et exports** : dans la fiche émission et le rapport JSON versionné, afficher niveau atteint, preuves, paramètres, couverture, limites et liens d'artefacts ; garder les résultats partiels après échec d'une étape. Ne pas ajouter les simples candidats aux compteurs de trames validées.
- **MIL-09 — Chiffrement** : distinguer contenu inconnu, illisible et chiffrement effectivement établi ; ne pas prétendre reconnaître ou déchiffrer un contenu chiffré sans preuve, clés et contexte autorisés.
- **MIL-10 — Traçabilité** : conserver identifiant et indices source, paramètres effectifs, version de l'algorithme et du profil, provenance des références et budgets. Permettre la reproduction sur le même extrait.

## Validation et jeu de tests

1. Créer des références synthétiques indépendantes par famille : paramètres connus, données attendues, variations de bruit, décalage de porteuse, dérive d'horloge, multitrajet et durée. Mesurer erreurs de symboles/bits après prise en compte des ambiguïtés.
2. Ajouter des témoins négatifs : bruit, porteuse, autres modulations, chevauchements, bursts tronqués et signaux hors bande ; vérifier l'abstention et les faux positifs, notamment l'absence d'attribution automatique militaire.
3. Pour chaque mode STANAG ou autre profil revendiqué, utiliser des vecteurs de référence indépendants et, lorsque disponibles et utilisables, des captures publiques annotées avec origine, licence, empreinte et résultat attendu. Tester profils proches et paramètres incorrects.
4. Séparer jeux de développement et d'évaluation par capture et source. Publier couverture, échantillonnage, taux de détection, fausses alertes, taux d'abstention, taux d'erreurs et intervalles évalués. Une référence synthétique seule ne prouve pas une réception réelle.
5. Tester interface et JSON : candidats non validés, état inconnu, absence de fréquence absolue, budget épuisé et cohérence des exports. Tester les limites des fenêtres fichier et SDR ; aucune continuité sans perte n'est supposée.
6. Pour FHSS/DSSS, tester cas synthétiques et contre-exemples (signaux indépendants, dérive, collisions), contraintes de bande et segments manquants ; rapporter résultats de caractérisation, sans attribution de système.

## Découpage proposé

- **P0** : catalogue et états d'avancement ; résultats et exports explicitant preuves et limites ; réutilisation des chaînes existantes, tests d'abstention.
- **P1** : compléter BLU/SSB et les primitives FSK/PSK pertinentes ; étude STANAG 4285 sur références indépendantes, puis implémentation du premier profil vérifiable.
- **P2** : profils documentés STANAG 4539 / MIL-STD-188-110, avec FEC et validation propres à chaque mode ; mesures de performance sur corpus distinct.
- **P3** : caractérisation des sauts et de l'étalement ; étude des variantes SINCGARS, HAVE QUICK et Link 11 sur signatures publiées et références disponibles. Présenter tout élément non démontré comme hypothèse ou recherche.

Le passage d'une étape à l'autre dépend de références accessibles et de résultats de validation reproductibles, pas du seul nom affiché dans l'interface.

## Références publiques

- [MIL-STD-188-110C — modems de données, texte officiel](https://quicksearch.dla.mil/Transient/14755EC485724B82B0A0EFEB1275EF76.pdf) : familles et exigences des modes, à associer à l'édition et à l'annexe applicables.
- [Description STANAG 4285 — Wavecom](https://www.wavecom.ch/content/ext/DecoderOnlineHelp/worddocuments/stanag42851.htm) : aperçu d'un mode HF.
- [MIL-STD-188-110B annexe C / STANAG 4539 — Wavecom](https://www.wavecom.ch/content/ext/monitoringsystemonlinehelp/worddocuments/mil188110bappendixcs.htm) : aperçu des profils PSK/QAM.
- [Plan technique IQScope](SPECIFICATIONS_TECHNIQUES.md), [PSK](PSK.md), [16-QAM](QAM16.md), et README : architecture et état réel.
