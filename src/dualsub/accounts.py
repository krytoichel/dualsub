import hashlib
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .database import connect

router = APIRouter(prefix='/api/auth')
hasher = PasswordHasher()
COOKIE = 'dualsub_session'
LIFETIME = timedelta(days=7)


def create_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS accounts (
        id BIGSERIAL PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        is_admin BOOLEAN NOT NULL DEFAULT FALSE
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY,
        account_id BIGINT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
        expires_at TIMESTAMPTZ NOT NULL
    )''')


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(default='', max_length=320)
    password: str = Field(default='', max_length=1024)


def normalize_email(email):
    if not email.strip():
        raise HTTPException(422, 'Укажите электронную почту')
    try:
        return validate_email(email.strip(), check_deliverability=False).normalized.casefold()
    except EmailNotValidError:
        raise HTTPException(422, 'Введите корректную электронную почту')


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        with connect() as db:
            user = db.execute('''SELECT a.id, email, is_admin FROM accounts a
                JOIN sessions s ON a.id = s.account_id
                WHERE token_hash = %s AND expires_at > NOW()''', (token_hash(token),)).fetchone()
            if user:
                return user
    raise HTTPException(401, 'Войдите в аккаунт')


def admin(user=Depends(current_user)):
    if not user['is_admin']:
        raise HTTPException(403, 'Требуются права администратора')
    return user


@router.post('/register', status_code=201)
def register(data: Credentials):
    email = normalize_email(data.email)
    if len(data.password) < 8:
        raise HTTPException(422, 'Пароль должен содержать не менее 8 символов')
    password_hash = hasher.hash(data.password)
    with connect() as db:
        created = db.execute('''INSERT INTO accounts (email, password_hash) VALUES (%s, %s)
            ON CONFLICT (email) DO NOTHING RETURNING id''', (email, password_hash)).fetchone()
        if not created:
            raise HTTPException(409, 'Эта электронная почта уже зарегистрирована')
    return {'message': 'Регистрация завершена'}


@router.post('/login')
def login(data: Credentials, request: Request, response: Response):
    with connect() as db:
        account = db.execute('SELECT * FROM accounts WHERE email = %s',
                             (data.email.strip().casefold(),)).fetchone()
    try:
        if not account:
            raise VerifyMismatchError()
        hasher.verify(account['password_hash'], data.password)
    except VerifyMismatchError:
        raise HTTPException(401, 'Неверная электронная почта или пароль')
    token = secrets.token_urlsafe(32)
    with connect() as db:
        db.execute('DELETE FROM sessions WHERE expires_at <= NOW() OR token_hash = %s',
                   (token_hash(request.cookies.get(COOKIE, '')),))
        db.execute('INSERT INTO sessions VALUES (%s, %s, NOW() + %s)',
                   (token_hash(token), account['id'], LIFETIME))
    response.set_cookie(COOKIE, token, httponly=True, samesite='strict',
                        secure=request.url.scheme == 'https', max_age=int(LIFETIME.total_seconds()))
    return {'email': account['email'], 'is_admin': account['is_admin']}


@router.get('/me')
def me(user=Depends(current_user)):
    return {'email': user['email'], 'is_admin': user['is_admin']}


@router.post('/logout', status_code=204)
def logout(request: Request, response: Response):
    with connect() as db:
        db.execute('DELETE FROM sessions WHERE token_hash = %s',
                   (token_hash(request.cookies.get(COOKIE, '')),))
    response.delete_cookie(COOKIE)
