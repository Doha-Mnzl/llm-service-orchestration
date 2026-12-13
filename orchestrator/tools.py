"""Liste blanche des outils que le LLM a le droit de demander.

Chaque outil est relié à un service et à une route. Les arguments sont validés
par un modèle pydantic avant tout appel : le LLM ne touche jamais la base.

- critical=True  : si le service tombe, on arrête l'analyse (ventes, analyse).
- critical=False : si le service tombe, réponse partielle avec avertissement (stocks, catalogue).
- requires_validation=True : l'action n'est exécutée qu'après validation humaine.
"""

import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class _Args(BaseModel):
    # Refuse tout argument inconnu inventé par le LLM.
    model_config = ConfigDict(extra="forbid")


def _short_id(prefix: str):
    """Complète une forme courte évidente écrite par le LLM : « P5 » → « P005 », « p03 » → « P003 ».

    Seuls un ou deux chiffres sont complétés (les identifiants ont au moins 3 chiffres) ; le
    format strict (pattern) est ensuite vérifié comme avant : « X12 » ou « P5a » restent refusés.
    """
    def normalize(value: Any) -> Any:
        if isinstance(value, str):
            m = re.fullmatch(rf"\s*{prefix}\s*(\d{{1,2}})\s*", value, flags=re.IGNORECASE)
            if m:
                return f"{prefix}{m.group(1).zfill(3)}"
            m = re.fullmatch(rf"\s*{prefix}(\d{{3,5}})\s*", value, flags=re.IGNORECASE)
            if m:
                return f"{prefix}{m.group(1)}"
        return value
    return BeforeValidator(normalize)


ProductId = Annotated[str, _short_id("P"), Field(pattern=r"^P\d{3,5}$", description="ex. P005")]
SupplierId = Annotated[str, _short_id("S"), Field(pattern=r"^S\d{3,5}$", description="ex. S152")]


# ---------- Arguments de chaque outil ----------

class SalesSummaryArgs(_Args):
    period_months: int = Field(1, ge=1, le=24, description="Période analysée en mois")
    category: Optional[str] = Field(None, max_length=50, description="Catégorie (optionnel)")


class SalesTrendArgs(_Args):
    product_id: ProductId = Field(..., description="Identifiant produit, ex. P012")
    months: int = Field(6, ge=1, le=24)


class StockLevelsArgs(_Args):
    product_ids: Optional[list[ProductId]] = Field(None, max_length=50)
    category: Optional[str] = Field(None, max_length=50)


class StockAlertsArgs(_Args):
    kind: Literal["overstock", "stockout", "all"] = "all"


class UnderperformingArgs(_Args):
    period_months: int = Field(1, ge=1, le=24)
    top_n: int = Field(5, ge=1, le=50)


class ReplacementsArgs(_Args):
    product_id: Optional[ProductId] = Field(None, description="Un seul produit, ex. P005")
    product_ids: Optional[list[ProductId]] = Field(
        None, min_length=1, max_length=10,
        description="Plusieurs produits en un seul appel (préférer cette forme dès qu'il y a 2 produits ou plus)")
    max_results: int = Field(3, ge=1, le=10)

    @model_validator(mode="after")
    def _un_seul_choix(self):
        if (self.product_id is None) == (self.product_ids is None):
            raise ValueError("indiquer soit product_id, soit product_ids")
        if self.product_ids is not None:
            # Un produit répété (le LLM le fait parfois) donnerait deux demandes RPC avec le même
            # identifiant de corrélation : on ne garde que la première occurrence, dans l'ordre.
            self.product_ids = list(dict.fromkeys(self.product_ids))
        return self


class CatalogSearchArgs(_Args):
    category: str = Field(..., max_length=50)
    query: Optional[str] = Field(None, max_length=100)
    max_price: Optional[float] = Field(None, gt=0)


class RecordDecisionArgs(_Args):
    product_id: ProductId
    action: Literal["remove", "replace", "keep"]
    replacement_id: Optional[SupplierId] = None
    reason: str = Field(..., min_length=3, max_length=300)


# ---------- Registre ----------

@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    service: Literal["sales", "inventory", "catalog", "analysis"]
    method: Literal["GET", "POST", "QUEUE"]
    path: str
    args_model: type[BaseModel]
    critical: bool
    requires_validation: bool = False


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool("get_sales_summary", "Ventes, chiffre d'affaires et marge par produit sur une période, "
             "avec les totaux exacts (champ totals) et l'évolution par rapport à la période précédente.",
             "sales", "GET", "/sales/summary", SalesSummaryArgs, critical=True),
        Tool("get_sales_trend", "Évolution mensuelle des ventes d'un produit.",
             "sales", "GET", "/sales/trend/{product_id}", SalesTrendArgs, critical=True),
        Tool("get_stock_levels", "Stock disponible et jours de couverture.",
             "inventory", "GET", "/stocks", StockLevelsArgs, critical=False),
        Tool("get_stock_alerts", "Produits en surstock ou en rupture.",
             "inventory", "GET", "/stocks/alerts", StockAlertsArgs, critical=False),
        Tool("find_underperforming_products", "Produits peu performants (analyse des ventes).",
             "analysis", "QUEUE", "analysis.underperforming", UnderperformingArgs, critical=True),
        Tool("find_replacements", "Produits fournisseurs pouvant remplacer un ou plusieurs produits "
             "(product_ids pour tous les produits d'un coup).",
             "analysis", "QUEUE", "analysis.replacements", ReplacementsArgs, critical=True),
        Tool("search_supplier_catalog", "Recherche dans le catalogue fournisseurs.",
             "catalog", "GET", "/catalog/search", CatalogSearchArgs, critical=False),
        Tool("record_decision", "Enregistre une décision (retrait/remplacement). Exige une validation humaine.",
             "catalog", "POST", "/decisions", RecordDecisionArgs, critical=False,
             requires_validation=True),
    ]
}


def _without_patterns(schema: Any) -> Any:
    """Schéma envoyé au LLM sans les « pattern » : Groq refuse sinon tout appel mal formaté
    (« P5 » au lieu de « P005 ») avant même que l'orchestrateur ne le voie, et le LLM répète
    souvent la même erreur à chaque nouvel essai. C'est l'orchestrateur qui contrôle le format
    (modèles pydantic ci-dessus), corrige les formes courtes évidentes et refuse le reste."""
    if isinstance(schema, dict):
        return {k: _without_patterns(v) for k, v in schema.items() if k != "pattern"}
    if isinstance(schema, list):
        return [_without_patterns(v) for v in schema]
    return schema


def to_openai_schema() -> list[dict]:
    """Format « tools » attendu par Groq et Ollama (API compatible OpenAI)."""
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": _without_patterns(t.args_model.model_json_schema()),
            },
        }
        for t in TOOLS.values()
    ]
