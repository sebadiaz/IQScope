# Tonalités audio

IQScope examine automatiquement les fichiers audio de récepteur WAV ou MP3 et les pistes AM et FM produites lors de l’analyse IQ, y compris les instantanés SDR. La synthèse indique les familles candidates. Ouvrir le canal, puis **Tonalités** sous le lecteur. Chaque bouton lance la lecture 50 ms avant le début estimé et la laisse continuer. Le CSV reprend les événements de cette piste. Pour préserver les zéros initiaux, importer la colonne `value` comme texte.

## Démo reproductible

Depuis la racine du dépôt, exécuter `python scripts/tone_demo.py demo-tones`. Les deux fichiers synthétiques durent 3,75 s.

* Charger `tones.wav` en mode audio de récepteur avec FFmpeg installé.
* Charger `tones-fm-48000.cf32` en mode IQ à 48 000 éch/s. Le canal FM est centré à +9 kHz. Choisir au moins 4 s d’analyse.

| Système | Résultat attendu | Méthode |
| --- | --- | --- |
| DTMF | 5, 2, # | 16 touches, deux pics à ±1,5 % des fréquences nominales, contrôle de puissance relative et de persistance |
| ZVEI-1 | 11230 | cinq tons de 70 ms, répétition E à 2 600 Hz |
| CCIR | 12345 | cinq tons de 100 ms, répétition E à 2 110 Hz |
| CTCSS | 88,5 Hz | 50 fréquences de 67 à 254,1 Hz, écart maximal de 0,65 Hz |

## Portée

Le rapport JSON expose `tone_scan` à la racine pour l’audio et dans chaque essai AM ou FM de `signals[].decoder_trials[]` pour les IQ. Chaque événement contient le système, la valeur candidate, les fréquences mesurées en Hz et les temps relatifs au lecteur en secondes. Les essais AM et FM peuvent produire des doublons. Les événements ne comptent pas comme trames validées.

L’analyse mono à 8 kHz couvre au plus 20 secondes et conserve les 128 premiers événements par piste. Les champs `duration_limited` et `omitted` signalent les limites appliquées par le détecteur. Les FFT courtes couvrent 30 ms au pas de 10 ms. Trois positions consécutives sont nécessaires en DTMF. Les impulsions brèves ou déformées peuvent être manquées. Les plans cinq tons couvrent les chiffres et la répétition E uniquement. La recherche CTCSS exige au moins 800 ms d’audio et utilise des fenêtres de 600 ms avec affinage par blocs de 100 ms.

Ces mesures n’établissent ni le protocole ni l’identité d’un émetteur. Une note musicale ou un ronflement à 100 Hz peut notamment imiter un CTCSS. Le filtrage audio du récepteur peut supprimer les basses fréquences. Les tests de référence sont synthétiques.
