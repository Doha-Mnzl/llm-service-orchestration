# Résultats du test de charge – Analysis Worker

## 1. Objectif

Évaluer l'impact de la réplication des Analysis Workers sur les performances du système, en mesurant le débit de traitement et la latence P95.

## 2. Configuration du test

- Nombre de workers : 1, 2 et 3.
- Requêtes de préchauffage : 4 par configuration.
- Requêtes mesurées : 3 séries de 24 requêtes.
- Total : 72 requêtes mesurées par configuration.
- Concurrence : 4 requêtes simultanées.
- Résultat attendu : 216 requêtes réussies sur 216.

## 3. Résultats expérimentaux

| Workers | Débit final (req/s) | Latence P95 (ms) | Requêtes réussies |
|---:|---:|---:|---:|
| 1 | 8,18 | 568,70 | 72/72 |
| 2 | 15,47 | 272,34 | 72/72 |
| 3 | 21,90 | 250,03 | 72/72 |

## 4. Graphique des résultats

Le graphique compare les performances obtenues selon le nombre de workers :

![Graphique des résultats](load-test-results.png)

## 5. Interprétation

L'augmentation du nombre de workers améliore le débit de traitement :

- Avec 1 worker, le débit est de 8,18 requêtes/s.
- Avec 2 workers, il atteint 15,47 requêtes/s, soit une amélioration importante.
- Avec 3 workers, il atteint 21,90 requêtes/s.

La latence P95 diminue également, passant de 568,70 ms avec un worker à 250,03 ms avec trois workers.

**Méthode de calcul du P95 :** le percentile 95 est calculé séparément pour chacune des trois séries de mesures. La valeur finale présentée dans le tableau correspond à la médiane des trois valeurs P95 obtenues.

Les trois configurations ont traité avec succès les 72 requêtes mesurées, sans échec.

Ces résultats montrent que la réplication des workers améliore la capacité de traitement et réduit le temps de réponse. Le gain de débit reste positif avec trois workers, tandis que la réduction de la latence devient moins importante entre deux et trois workers.

## 6. Conclusion

La configuration avec trois Analysis Workers offre le meilleur débit parmi les configurations testées, avec une latence P95 plus faible. Elle constitue donc la meilleure configuration observée dans ce test, dans les conditions expérimentales utilisées.