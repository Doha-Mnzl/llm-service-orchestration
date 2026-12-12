"""Langue de réponse (français, anglais ou arabe), choisie par l'orchestrateur.

Le LLM a tendance à répondre en français, car le prompt système et les résultats des services sont
en français. L'orchestrateur détermine donc la langue de façon déterministe et la transmet au LLM
comme consigne explicite :
1. une demande explicite de langue l'emporte (« réponds en arabe », « answer in English »,
   « أجب بالفرنسية ») ;
2. sinon, une question écrite en alphabet arabe reçoit une réponse en arabe ;
3. sinon, une question dont les mots courants sont anglais reçoit une réponse en anglais ;
4. sinon, français (langue par défaut).
"""

import re

FR, EN, AR = "fr", "en", "ar"

_NAMES = {FR: "French", EN: "English", AR: "Arabic"}

# Demandes explicites de langue de réponse, dans les trois langues.
_EXPLICIT = [
    (AR, r"\b(?:en|in)\s+arabe?\b|\barabic\b|بالعربية|باللغة العربية|بالعربي"),
    (EN, r"\ben\s+anglais\b|\bin\s+english\b|\benglish\s+please\b|بالإنجليزية|بالانجليزية|باللغة الإنجليزية"),
    (FR, r"\ben\s+fran[cç]ais\b|\bin\s+french\b|بالفرنسية|باللغة الفرنسية"),
]

_ARABIC_LETTER = re.compile(r"[؀-ۿ]")

_EN_WORDS = {
    "the", "which", "what", "how", "is", "are", "do", "does", "should", "i", "we", "our", "my",
    "products", "product", "sales", "stock", "out", "of", "this", "month", "show", "list", "find",
    "remove", "replace", "with", "and", "for", "in", "best", "top", "margin", "revenue", "supplier",
    "catalog", "catalogue", "cables", "under", "overstocked", "overstock", "replacements",
}
_FR_WORDS = {
    "le", "la", "les", "des", "du", "de", "un", "une", "quels", "quelles", "quel", "quelle",
    "est", "sont", "dois", "je", "nous", "ce", "mois", "produits", "produit", "ventes", "et",
    "par", "quoi", "retirer", "remplacer", "rupture", "surstock", "cherche", "trouve", "dans",
    "fournisseurs", "marge", "chiffre", "affaires", "comment", "où", "moins", "plus",
}


def answer_language(question: str) -> str:
    """Code de la langue de réponse : "fr", "en" ou "ar"."""
    text = question.lower()
    for code, pattern in _EXPLICIT:
        if re.search(pattern, text):
            return code
    letters = [c for c in text if c.isalpha()]
    if letters and sum(bool(_ARABIC_LETTER.match(c)) for c in letters) / len(letters) > 0.3:
        return AR
    words = re.findall(r"[a-zà-ÿ']+", text)
    en = sum(w in _EN_WORDS for w in words)
    fr = sum(w in _FR_WORDS for w in words)
    return EN if en > fr else FR


def language_instruction(question: str) -> str:
    """Consigne ajoutée au prompt système pour cette question."""
    name = _NAMES[answer_language(question)]
    return (f"Answer language: {name}. Write the whole final answer in {name}: sentences, table "
            f"headers, and the `reason` field of every record_decision call. Tool results are in "
            f"French: translate their labels into {name}, but never translate product IDs "
            f"(P003, S152) or product names.")
