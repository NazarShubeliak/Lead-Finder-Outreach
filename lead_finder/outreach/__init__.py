"""Outreach: черга персональних листів, надсилання (SMTP), відповіді (IMAP), нагадування.

  config      налаштування з .env (пошта, підпис, паузи)
  templates   тексти листів і повідомлень, підстановка змінних
  store       файл черги: читання, атомарний запис, пріоритет
  prepare     складання черги з бази компаній
  mailer      SMTP / IMAP
  telegram    звіт у Telegram-бот
  cli         команди: python -m lead_finder.outreach ...
"""
