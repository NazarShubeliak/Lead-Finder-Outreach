"""Послуги агенцій, які шукаємо на сайтах, і як їх назвати в листі кожною мовою."""

# назва в черзі (колонка services, українською) -> (назва англійською, ключові слова на сайті)
SERVICES = {
    "таргетовану рекламу": ("paid social", ["таргет", "target", "meta ads", "facebook ads", "instagram ads",
                                            "paid social"]),
    "контекстну рекламу": ("PPC", ["контекст", "google ads", "ppc", "пошукова реклама", "pay-per-click",
                                   "search ads"]),
    "SMM": ("social media marketing", ["smm", "соцмереж", "соц. мереж", "social media"]),
    "SEO": ("SEO", ["seo", "просування сайт"]),
    "TikTok-рекламу": ("TikTok ads", ["tiktok ads", "реклама в tiktok", "реклама tiktok"]),
}


def find_services(text: str) -> list[str]:
    """Послуги, згадані в тексті сторінки (текст у нижньому регістрі)."""
    return [name for name, (_, kws) in SERVICES.items() if any(k in text for k in kws)]


def services_phrase(found: list[str], lang: str = "uk") -> str:
    if lang == "en":
        names = [SERVICES[s][0] if s in SERVICES else s for s in found]
        if not names:
            return "work on advertising for clients"
        if len(names) == 1:
            return f"run {names[0]} for clients"
        return f"run {', '.join(names[:-1])} and {names[-1]} for clients"
    if not found:
        return "працюєте з рекламою для клієнтів"
    if len(found) == 1:
        return f"ведете {found[0]} для клієнтів"
    return f"ведете {', '.join(found[:-1])} та {found[-1]} для клієнтів"
