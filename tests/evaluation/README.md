# Évaluation du choix des outils par le LLM

30 questions réparties en 5 catégories (`questions.json`) : retrait et remplacement, stocks, ventes,
catalogue fournisseurs, hors périmètre et pièges. Pour chacune : les outils qui **doivent** être appelés,
ceux qui sont tolérés, ceux qui sont **interdits**, et les arguments attendus (ex. `product_id = P004`,
`months = 12`). Les services sont les faux services de l'orchestrateur : seul le LLM varie.

Une question est **réussie** si les outils attendus sont appelés, sans outil en trop ni outil interdit,
avec les bons arguments, et sans décision exécutée sans validation humaine.

```bash
python -m tests.evaluation.evaluate run --provider fake              # référence (règles par mots-clés)
python -m tests.evaluation.evaluate run --provider groq --pause 20   # vrai LLM, lit .env (≈ 25 min)
python -m tests.evaluation.evaluate run --provider groq --pause 20 --resume   # reprendre après un arrêt
python -m tests.evaluation.evaluate run --provider groq --only R02,V03   # rejouer quelques questions
python -m tests.evaluation.evaluate report                           # results/summary.md + results/chart.png
```

`--pause 20` espace les questions pour rester sous la limite de l'offre gratuite de Groq. Le détail de
chaque question (outils, arguments, statut, temps, réponse) est dans `results/eval_<fournisseur>.json`,
enregistré après chaque question. Le graphique demande `pip install matplotlib`.
