"""Provision a separate administrator locally. Never promote an existing registration."""
from getpass import getpass

from fastapi import HTTPException
from dualsub.accounts import hasher, normalize_email
from dualsub.database import connect

try:
    email = normalize_email(input('Почта администратора: '))
except HTTPException as error:
    raise SystemExit(error.detail)

password = getpass('Пароль: ')
if not 8 <= len(password) <= 1024 or password != getpass('Повторите пароль: '):
    raise SystemExit('Нужны совпадающие пароли длиной от 8 до 1024 символов.')

with connect() as db:
    created = db.execute('''INSERT INTO accounts (email, password_hash, is_admin)
        VALUES (%s, %s, TRUE) ON CONFLICT DO NOTHING RETURNING id''',
        (email, hasher.hash(password))).fetchone()
    if not created:
        raise SystemExit('Почта уже занята. Используйте отдельную почту администратора.')
print('Администратор создан.')
