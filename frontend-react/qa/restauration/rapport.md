# Restauration de Ruixen Moon Chat et TraceRocket

**GO pour la présentation des deux interfaces.** La version de référence est le commit `b337794` sur `develop`. Le code applicatif modifié se limite à quatre fichiers dans `src/components/ui/` : `ruixen-moon-chat.tsx`, `chat.css`, `tracerocket-reports-dashboard.tsx` et `dashboard.css`. Le composant de démonstration fourni est adapté dans `src/demo.tsx`.

L’accueil conversationnel utilise le PNG original de Ruixen servi localement, un titre centré, un champ animé et huit suggestions métier actives. Le fond est fixe, les commandes occupent une colonne de 768 px au maximum et le groupe de saisie conserve la marge basse de 20 vh de la référence. La question part vers l’orchestrateur. La trace, les propositions et les confirmations utilisent les composants du projet. Le bouton d’envoi devient actif dès que la question contient du texte. [Référence Ruixen](https://preview.21st.dev/@ruixen.ui/components/ruixen-moon-chat)

Le tableau de bord rassemble les KPI dans le panneau de trajectoire, avec une courbe émeraude, des compteurs d’alerte à droite et les tableaux en dessous. Les points sélectionnables et la table détaillée conservent les valeurs mensuelles mesurées. [Référence TraceRocket](https://21st.dev/@wrapcoders/components/tracerocket-reports-dashboard)

Le projet utilise la structure shadcn avec `@/components/ui` résolu vers `src/components/ui`, les styles globaux dans `src/index.css` et les styles des deux pages à côté des composants. Lucide React, Tailwind CSS et TypeScript étaient installés.

| Parcours | Avant | Après |
|---|---|---|
| Assistant · ordinateur | [PNG](avant-assistant-desktop.png) | [PNG](ruixen-desktop.png) |
| Assistant · mobile | [PNG](avant-assistant-mobile.png) | [PNG](ruixen-mobile.png) |
| Tableau de bord · ordinateur | [PNG](avant-dashboard-desktop.png) | [PNG](apres-dashboard-desktop.png) |
| Tableau de bord · mobile | [PNG](avant-dashboard-mobile.png) | [PNG](apres-dashboard-mobile.png) |

Les huit captures utilisent les services de recette et le jeu commercial généré, à 1440 × 900 et 375 × 812. Le build avant restauration a été reconstruit depuis Git. Les deux versions ont été capturées depuis des sessions vierges.

| Contrôle | Résultat |
|---|---|
| TypeScript et build Vite | PASS |
| Passerelle HTTP | PASS · 4 tests |
| Contrats de conversation, décisions, indisponibilités et données partielles | PASS · parcours Chromium sur fixtures |
| Interactions clavier, filtres, navigation et deux thèmes | PASS · 6 configurations Chromium sur fixtures |
| Rendu sur services réels | PASS · deux pages, ordinateur et mobile, sans débordement horizontal ni exception JavaScript |
| Vérification visuelle et accessibilité ciblée | PASS · retour de focus, boutons de suggestion utilisables au clavier, saisie nommée, valeurs et table accessibles |

Skills appliqués : `example-skills:frontend-design`, `example-skills:webapp-testing` et `web-design-guidelines`. [Validation de l’intégration réelle](../integration-reelle/rapport.md)

**Limite pour la vidéo.** Lors de la question réelle « Ventes et marge », la lecture des ventes a réussi en 55 ms. Groq a ensuite renvoyé HTTP 429. Verdict NO-GO pour une démonstration conversationnelle complète dans les conditions testées. [Trace réelle](question-reelle.json)

## Animation de la saisie et de la conversation

Le champ passe de 320 × 48 px à une largeur maximale de 480 px et une hauteur initiale de 116 px. Un brouillon conserve le champ ouvert. Dans la conversation, un trait indigo et émeraude reprend les couleurs du champ dès l’envoi par Entrée. Il accompagne l’analyse puis ralentit à la réception de la réponse. Une erreur ou une réponse partielle reçoit un accent distinct et un libellé. En mouvement réduit, le trait reste fixe.

Le composant réutilisable se trouve dans `src/components/ui/ai-chat-input.tsx`, avec son style dédié. Tailwind charge `tw-animate-css` depuis `src/index.css`. Dans l’Assistant, seul le texte est transmis à l’orchestrateur. Les options de modèle, d’effort et de pièces jointes sont réservées au composant de démonstration. La dictée utilise la reconnaissance vocale du navigateur lorsqu’elle est disponible.

[Animation après Entrée · réponse de test](saisie-et-reponse.webm) · [Champ ouvert sur ordinateur](saisie-ouverte-desktop.png) · [Champ ouvert sur mobile](saisie-ouverte-mobile.png)
