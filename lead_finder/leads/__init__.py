"""Пошук компаній і збір їхніх контактів з сайтів у CSV.

  places    Google Places API (New): компанії за текстовим запитом
  extract   розбір HTML: email, телефони, соцмережі, посилання на контакти
  crawler   обхід сайтів компаній
  storage   CSV з базою компаній
  cli       python -m lead_finder.leads ...
"""
