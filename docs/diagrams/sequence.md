# Diagramme de séquence — une question du responsable, de bout en bout

Exemple : « Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ? »

Le LLM planifie (il choisit les outils), l'orchestrateur contrôle et exécute, le responsable valide.
Le LLM ne touche jamais la base de données et n'écrit jamais de SQL.

```mermaid
sequenceDiagram
    autonumber
    actor R as Responsable
    participant UI as Interface (Streamlit)
    participant O as Orchestrateur (FastAPI)
    participant L as LLM (Groq / faux LLM / Ollama)
    participant V as Service ventes
    participant S as Service stocks
    participant Q as RabbitMQ
    participant W as Worker analyse (x2)
    participant C as Service catalogue

    R->>UI: Pose sa question
    UI->>O: POST /chat {message}

    loop Boucle LLM → contrôle → exécution (max 15 étapes, 15 appels d'outils)
        O->>L: Messages + liste des 8 outils autorisés
        L-->>O: Appels d'outils demandés (ex. find_underperforming_products)
        Note over O: Contrôle : outil dans la liste ?<br/>arguments valides (pydantic) ?<br/>limite d'appels respectée ?<br/>sinon → appel refusé (rejected)

        alt Outil REST (ventes, stocks, catalogue)
            O->>V: GET /sales/... (timeout 5 s)
            V-->>O: Résultat JSON
            O->>S: GET /stocks/... (timeout 5 s, 2 reprises)
            S-->>O: Résultat JSON
        else Outil d'analyse (file RabbitMQ)
            O->>Q: Message persistant (reply_to, correlation_id, expiration 15 s)
            Q->>W: Tâche donnée à un worker libre
            alt analysis.underperforming
                W->>V: Lit les ventes
                W->>S: Lit les stocks par lots de 50
            else analysis.replacements
                W->>C: Cherche les candidats de remplacement
            end
            W-->>Q: Réponse (même correlation_id)
            Q-->>O: Résultat de l'analyse
        end

        O->>L: Résultats des outils
    end

    L-->>O: Proposition + explication (record_decision demandé)
    Note over O: record_decision n'est jamais exécuté directement :<br/>l'action est mise en attente (pending_validation)
    O-->>UI: Réponse + suivi des appels + action en attente
    UI-->>R: Affiche la proposition avec Valider / Refuser

    R->>UI: Clique Valider (ou Refuser) + son nom
    UI->>O: POST /actions/{id}/decision {approved, decided_by}
    O->>C: POST décision<br/>Authorization: Bearer CATALOG_TOKEN<br/>Idempotency-Key: id de l'action
    C-->>O: Décision enregistrée
    O-->>UI: executed (approbation) ou refused (refus)
    UI-->>R: Confirmation
```

## Cas de panne (non dessinés pour garder le schéma lisible)

| Panne | Comportement de l'orchestrateur |
|---|---|
| Service stocks ou catalogue indisponible | 2 reprises, puis réponse partielle avec un avertissement (`status: partial`) |
| Service ventes ou analyse indisponible | Arrêt de l'analyse, message clair, aucune réponse inventée (`status: stopped`) |
| Un worker tombe | RabbitMQ redonne la tâche à l'autre worker |
| LLM indisponible | Message d'erreur clair (`status: error`) après 2 reprises |
| Catalogue refuse la décision (ex. 401) | Statut `failed`, l'action reste en attente pour être revalidée, jamais d'erreur 500 |
