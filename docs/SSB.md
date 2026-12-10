# Écoute BLU / SSB candidate

Pour chaque bande détectée de 800 à 6500 Hz dont l’analyse de canal est
activée, IQScope propose deux écoutes USB et LSB. Il estime deux porteuses
possibles à partir des quantiles 1 % et 99 % de puissance du canal et suppose
une limite audio basse de 300 Hz. Les deux hypothèses sont essayées ; elles
ne constituent pas une identification automatique du mode, de la parole ou
de l’émetteur.

Chaque hypothèse translate le canal, isole la bande audio correspondante
300–3000 Hz avec un filtre complexe, puis exporte un WAV mono à 48 kHz.
Le réglage de porteuse, les paramètres et la durée analysée figurent dans
le rapport. L’audio est limité aux dix premières secondes ou 480 000
échantillons du canal ; l’interface signale une limitation effective.

La fréquence de porteuse est estimée car la porteuse BLU peut être supprimée.
Un bord spectral imprécis, un silence ou un signal voisin décale ou tronque
l’audio. Une bande CW, FSK ou du bruit peuvent aussi produire ces écoutes.
Les paramètres sont relatifs au centre IQ, sans inférence d’une fréquence RF
absolue inconnue. Les WAV sont normalisés pour l’écoute et ne préservent pas
l’amplitude absolue.

Les tests utilisent des signaux IQ USB et LSB synthétiques, créés par
transformation de Hilbert et translation, et comparent l’audio récupéré au
signal attendu pour la porteuse supposée. Ces tests vérifient les deux voies,
les exports et les limites de durée ; aucune capture RF ou réception SDR
matérielle n’est encore validée pour ce mode.

## Réglage fin

Dans chaque carte USB ou LSB, une correction de porteuse de −1000 à
+1000 Hz peut être appliquée à l'audio candidat, puis téléchargée. Une
correction positive abaisse les fréquences audio USB et augmente celles
LSB. La correction est appliquée au WAV de cette fenêtre, y compris pour
un instantané SDR ou une fenêtre de scan. Elle décale l'audio déjà filtré :
elle ne restitue pas les fréquences éliminées par le filtre initial. Chaque
application repart de l'audio candidat d'origine ; elle ne s'accumule pas.
