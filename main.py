import asyncio
import logging
import random
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta
from typing import Optional, Tuple, List, Dict, Any
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from decimal import Decimal, getcontext
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

getcontext().prec = 1000

# ====== НАСТРОЙКИ ======
BOT_TOKEN = "8602547897:AAFssZUf0bROAlFYQKeVvCp0LPK7GZblZBg"
ADMIN_IDS = [69198496]
SUPPORT_USERNAME = "internetcomunity"

# Константы
START_BONUS = "150000"
BONUS_AMOUNT = "45000"
MINES_MULTIPLIER_PER_STEP = 0.2
MINES_COUNT = 4
GAME_TIMEOUT_MINUTES = 5
MAX_BET = "1000000000000"  # 1 триллион
MAX_CASES_PER_OPEN = 50
TRANSACTION_CLEANUP_DAYS = 30
LOCK_TIMEOUT = 30

# URL для Mini App (ЗАМЕНИТЕ НА СВОЙ!)
MINI_APP_URL = "https://kronos2008.github.io/Trwet/"

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
scheduler = AsyncIOScheduler()

# Словарь для блокировок пользователей
user_locks = {}
lock_last_used = {}

class AdminStates(StatesGroup):
    waiting_for_user_id = State()
    waiting_for_amount = State()
    waiting_for_broadcast = State()
    waiting_for_reset_user_id = State()
    waiting_for_promo_code = State()
    waiting_for_promo_amount = State()
    waiting_for_promo_uses = State()
    waiting_for_promo_input = State()

# ====== ФУНКЦИИ ДЛЯ ФОРМАТИРОВАНИЯ ЧИСЕЛ ======
def format_number(num) -> str:
    """Форматирует число из строки с пробелами"""
    try:
        num_str = str(num)
        
        if 'e' in num_str.lower() or '.' in num_str:
            from decimal import Decimal
            d = Decimal(str(num))
            num_str = format(d, 'f')
            if '.' in num_str:
                num_str = num_str.rstrip('0').rstrip('.')
        
        is_negative = False
        if num_str.startswith('-'):
            is_negative = True
            num_str = num_str[1:]
        
        if len(num_str) > 50:
            first_part = num_str[:30]
            last_part = num_str[-15:]
            return f"{'-' if is_negative else ''}{first_part}...{last_part}"
        
        formatted = ''
        for i, char in enumerate(reversed(num_str)):
            if i > 0 and i % 3 == 0:
                formatted = ' ' + formatted
            formatted = char + formatted
        
        return ('-' + formatted) if is_negative else formatted
        
    except Exception as e:
        logger.error(f"Ошибка форматирования числа {num}: {e}")
        return str(num)

def parse_amount(amount_str: str) -> Optional[str]:
    try:
        amount_str = amount_str.strip().replace(' ', '').replace(',', '')
        is_negative = False
        if amount_str.startswith('-'):
            is_negative = True
            amount_str = amount_str[1:]
        
        if amount_str.upper().endswith('K'):
            num = float(amount_str[:-1]) * 1000
            result = str(int(num))
        elif amount_str.upper().endswith('M'):
            num = float(amount_str[:-1]) * 1_000_000
            result = str(int(num))
        elif amount_str.upper().endswith('B'):
            num = float(amount_str[:-1]) * 1_000_000_000
            result = str(int(num))
        else:
            int(amount_str)
            result = amount_str
        
        return '-' + result if is_negative else result
    except Exception as e:
        logger.error(f"Ошибка парсинга суммы {amount_str}: {e}")
        return None

async def animate_case(message: Message, case_name: str):
    msg = await message.answer("🎁 [□□□□□□□□□□] 0%")
    await asyncio.sleep(0.3)
    await msg.edit_text("🎁 [▓▓▓▓▓▓▓▓▓▓] 25%")
    await asyncio.sleep(0.3)
    await msg.edit_text("🎁 [▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓] 50%")
    await asyncio.sleep(0.3)
    await msg.edit_text("🎁 [▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓] 75%")
    await asyncio.sleep(0.3)
    await msg.edit_text("🎁 [▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓] 100%")
    await asyncio.sleep(0.3)
    await msg.delete()
    return await message.answer(f"✨ {case_name} открыт! Результат:")

# ====== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ======
def validate_bet(bet: str, balance: str) -> Tuple[bool, str]:
    """Проверяет корректность ставки"""
    try:
        if bet.startswith('-'):
            return False, "❌ Ставка не может быть отрицательной"
        
        if '.' in bet or ',' in bet:
            return False, "❌ Ставка должна быть целым числом"
        
        bet_decimal = Decimal(bet)
        
        if bet_decimal <= 0:
            return False, "❌ Ставка должна быть больше 0"
        
        if bet_decimal > Decimal(MAX_BET):
            return False, f"❌ Максимальная ставка: {format_number(MAX_BET)} GRAM"
        
        if bet_decimal < 5:
            return False, "❌ Минимальная ставка: 5 GRAM"
        
        if bet_decimal > Decimal(balance.replace(' ', '')):
            return False, "❌ Недостаточно средств"
        
        return True, "✅ Ставка принята"
    except Exception as e:
        logger.error(f"Ошибка валидации ставки {bet}: {e}")
        return False, "❌ Некорректная сумма"

async def get_user_lock(user_id: int) -> asyncio.Lock:
    """Получает или создает блокировку для пользователя"""
    current_time = time.time()
    expired_locks = [uid for uid, last_time in lock_last_used.items() 
                    if current_time - last_time > LOCK_TIMEOUT]
    for uid in expired_locks:
        if uid in user_locks:
            del user_locks[uid]
        if uid in lock_last_used:
            del lock_last_used[uid]
    
    if user_id not in user_locks:
        user_locks[user_id] = asyncio.Lock()
    
    lock_last_used[user_id] = current_time
    return user_locks[user_id]

# ====== КЛАСС ДЛЯ РАБОТЫ С SQLite ======
class SQLiteDatabase:
    def __init__(self):
        self.db_file = 'gram_bot.db'
        self.init_db()
        self.top_cache = []
        self.top_cache_time = 0
        self.last_transaction_hash = {}
        logger.info(f"📁 База данных SQLite создана/подключена")

    def get_connection(self):
        conn = sqlite3.connect(self.db_file, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        return conn

    def init_db(self):
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    balance TEXT DEFAULT '0',
                    last_bonus TIMESTAMP,
                    is_admin INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    used_promocodes TEXT DEFAULT '[]'
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_id INTEGER,
                    to_id INTEGER,
                    amount TEXT,
                    type TEXT,
                    chat_id INTEGER,
                    comment TEXT,
                    transaction_hash TEXT UNIQUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS mines_games (
                    user_id INTEGER PRIMARY KEY,
                    chat_id INTEGER,
                    bet TEXT,
                    current_win TEXT,
                    mines_positions TEXT,
                    opened_cells TEXT DEFAULT '[]',
                    status TEXT DEFAULT 'active',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS box_games (
                    user_id INTEGER PRIMARY KEY,
                    chat_id INTEGER,
                    bet TEXT,
                    gold_box INTEGER,
                    opened_boxes TEXT DEFAULT '[]',
                    status TEXT DEFAULT 'active',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS bonus_cases (
                    user_id INTEGER PRIMARY KEY,
                    last_bonus TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS skins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    name TEXT,
                    rarity TEXT,
                    price TEXT,
                    case_type TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS secret_room_games (
                    user_id INTEGER PRIMARY KEY,
                    chat_id INTEGER,
                    bet TEXT,
                    current_win TEXT,
                    treasure_doors TEXT,
                    monster_doors TEXT,
                    empty_doors TEXT,
                    opened_doors TEXT DEFAULT '[]',
                    doors_count INTEGER DEFAULT 0,
                    treasures_found INTEGER DEFAULT 0,
                    multiplier REAL DEFAULT 1.0,
                    status TEXT DEFAULT 'active',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS promocodes (
                    code TEXT PRIMARY KEY,
                    amount TEXT,
                    max_uses INTEGER,
                    uses INTEGER DEFAULT 0,
                    active INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            conn.commit()
            logger.info("✅ Таблицы созданы/проверены")
        except Exception as e:
            logger.error(f"❌ Ошибка инициализации БД: {e}")
        finally:
            if conn:
                conn.close()

    # ====== МЕТОДЫ ДЛЯ ПОЛЬЗОВАТЕЛЕЙ ======
    
    def get_or_create_user(self, user_id: int, username: str = None,
                          first_name: str = None, last_name: str = None) -> dict:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
                user = cursor.fetchone()
                
                if user:
                    cursor.execute('''
                        UPDATE users SET username = ?, first_name = ?, last_name = ?
                        WHERE user_id = ?
                    ''', (username, first_name, last_name, user_id))
                    conn.commit()
                    cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
                    user = cursor.fetchone()
                else:
                    cursor.execute('''
                        INSERT INTO users (user_id, username, first_name, last_name, balance)
                        VALUES (?, ?, ?, ?, '0')
                    ''', (user_id, username, first_name, last_name))
                    conn.commit()
                    cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
                    user = cursor.fetchone()
                    logger.info(f"👤 Создан новый пользователь {user_id}")
                    self.top_cache = []
                
                return dict(user)
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_or_create_user) для {user_id}: {e}")
                return {}
            finally:
                if conn:
                    conn.close()
        return {}

    def get_user(self, user_id: int) -> Optional[dict]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
                user = cursor.fetchone()
                return dict(user) if user else None
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_user) для {user_id}: {e}")
                return None
            finally:
                if conn:
                    conn.close()
        return None

    def get_user_by_username(self, username: str) -> Optional[dict]:
        username = username.lower().replace('@', '')
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT * FROM users WHERE username = ?', (username,))
                user = cursor.fetchone()
                return dict(user) if user else None
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_user_by_username) для {username}: {e}")
                return None
            finally:
                if conn:
                    conn.close()
        return None

    def get_balance(self, user_id: int) -> str:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
                result = cursor.fetchone()
                if not result:
                    logger.warning(f"Пользователь {user_id} не найден при запросе баланса")
                    return '0'
                return str(result['balance'])
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_balance) для {user_id}: {e}")
                return '0'
            finally:
                if conn:
                    conn.close()
        return '0'

    def update_balance(self, user_id: int, amount) -> Tuple[bool, str, str]:
        """Возвращает (успех, сообщение, новый баланс)"""
        conn = None
        
        amount_str = str(amount)
        
        if amount_str.startswith('-'):
            current = Decimal(self.get_balance(user_id).replace(' ', ''))
            if current < Decimal(amount_str.replace('-', '').replace(' ', '')):
                logger.warning(f"Попытка уйти в минус: {user_id}, сумма {amount_str}")
                return False, "❌ Недостаточно средств", self.get_balance(user_id)
        
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
                current = cursor.fetchone()
                if not current:
                    return False, "❌ Пользователь не найден", '0'
                
                current_balance = str(current['balance'])
                
                try:
                    current_dec = Decimal(str(current_balance).replace(' ', ''))
                    amount_dec = Decimal(str(amount_str).replace(' ', ''))
                    new_dec = current_dec + amount_dec
                    
                    if new_dec == new_dec.to_integral():
                        new_balance = str(int(new_dec))
                    else:
                        new_balance = format(new_dec, 'f').rstrip('0').rstrip('.')
                        
                except Exception as e:
                    logger.error(f"Ошибка при сложении для {user_id}: {e}")
                    return False, "❌ Ошибка при расчете баланса", current_balance
                
                cursor.execute('UPDATE users SET balance = ? WHERE user_id = ?', (new_balance, user_id))
                conn.commit()
                
                self.top_cache = []
                
                logger.info(f"💰 Баланс {user_id} изменен на {amount_str}")
                return True, "✅ Баланс обновлен", new_balance
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (update_balance) для {user_id}: {e}")
                return False, "❌ Ошибка базы данных", self.get_balance(user_id)
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка обновления баланса", self.get_balance(user_id)

    def reset_balance(self, user_id: int) -> Tuple[bool, str, str]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
                result = cursor.fetchone()
                if not result:
                    return False, "❌ Пользователь не найден", '0'
                
                old_balance = str(result['balance'])
                
                cursor.execute('UPDATE users SET balance = ? WHERE user_id = ?', ('0', user_id))
                conn.commit()
                
                self.add_transaction({
                    'from_id': user_id,
                    'amount': old_balance,
                    'type': 'balance_reset'
                })
                
                self.top_cache = []
                
                logger.info(f"🔄 Баланс {user_id} обнулен")
                return True, "✅ Баланс обнулен", old_balance
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (reset_balance) для {user_id}: {e}")
                return False, "❌ Ошибка базы данных", '0'
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка обнуления баланса", '0'

    def is_admin(self, user_id: int) -> bool:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT is_admin FROM users WHERE user_id = ?', (user_id,))
                result = cursor.fetchone()
                return bool(result and result['is_admin'])
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (is_admin) для {user_id}: {e}")
                return False
            finally:
                if conn:
                    conn.close()
        return False

    def get_all_users(self) -> List[dict]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT * FROM users')
                users = []
                for row in cursor.fetchall():
                    user = dict(row)
                    if user['balance'] is not None:
                        user['balance'] = str(user['balance'])
                    else:
                        user['balance'] = '0'
                    users.append(user)
                return users
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_all_users): {e}")
                return []
            finally:
                if conn:
                    conn.close()
        return []

    def get_top_users(self, limit: int = 10) -> List[dict]:
        current_time = time.time()
        
        if self.top_cache and current_time - self.top_cache_time < 60:
            return self.top_cache[:limit]
        
        all_users = self.get_all_users()
        all_users.sort(key=lambda x: Decimal(str(x['balance']).replace(' ', '')), reverse=True)
        
        self.top_cache = all_users
        self.top_cache_time = current_time
        
        return all_users[:limit]

    def get_stats(self) -> dict:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT COUNT(*) as count FROM users')
                total_users = cursor.fetchone()['count']
                
                cursor.execute('SELECT balance FROM users')
                balances = cursor.fetchall()
                total_balance = Decimal('0')
                for b in balances:
                    try:
                        bal_str = str(b['balance']) if b['balance'] is not None else '0'
                        total_balance += Decimal(bal_str)
                    except Exception as e:
                        logger.error(f"Ошибка при суммировании баланса: {e}")
                
                cursor.execute('''
                    SELECT COUNT(*) as count FROM users 
                    WHERE date(created_at) = date('now')
                ''')
                today_users = cursor.fetchone()['count']
                
                return {
                    'total_users': total_users,
                    'total_balance': str(total_balance),
                    'today_users': today_users
                }
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_stats): {e}")
                return {'total_users': 0, 'total_balance': '0', 'today_users': 0}
            finally:
                if conn:
                    conn.close()
        return {'total_users': 0, 'total_balance': '0', 'today_users': 0}

    # ====== МЕТОДЫ ДЛЯ БОНУСОВ ======
    
    def can_get_bonus(self, user_id: int) -> Tuple[bool, Optional[datetime]]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT last_bonus FROM users WHERE user_id = ?', (user_id,))
                result = cursor.fetchone()
                
                if not result or not result['last_bonus']:
                    return True, None
                
                last_bonus = datetime.fromisoformat(result['last_bonus'])
                next_bonus = last_bonus + timedelta(hours=24)
                now = datetime.now()
                
                return now >= next_bonus, next_bonus
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (can_get_bonus) для {user_id}: {e}")
                return False, None
            finally:
                if conn:
                    conn.close()
        return False, None

    def give_bonus(self, user_id: int) -> Tuple[bool, str]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
                current = cursor.fetchone()
                if not current:
                    return False, "❌ Пользователь не найден"
                
                current_balance = str(current['balance'])
                
                try:
                    current_dec = Decimal(current_balance.replace(' ', ''))
                    bonus_dec = Decimal(BONUS_AMOUNT)
                    new_dec = current_dec + bonus_dec
                    new_balance = str(new_dec)
                except Exception as e:
                    logger.error(f"Ошибка при начислении бонуса {user_id}: {e}")
                    return False, "❌ Ошибка при начислении бонуса"
                
                cursor.execute('''
                    UPDATE users SET balance = ?, last_bonus = ? 
                    WHERE user_id = ?
                ''', (new_balance, datetime.now().isoformat(), user_id))
                conn.commit()
                
                self.add_transaction({
                    'to_id': user_id,
                    'amount': BONUS_AMOUNT,
                    'type': 'daily_bonus'
                })
                
                self.top_cache = []
                
                logger.info(f"🎁 Бонус {BONUS_AMOUNT} выдан {user_id}")
                return True, "✅ Бонус получен"
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (give_bonus) для {user_id}: {e}")
                return False, "❌ Ошибка базы данных"
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка при выдаче бонуса"

    def give_start_bonus(self, user_id: int) -> Tuple[bool, str]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
                current = cursor.fetchone()
                if not current:
                    return False, "❌ Пользователь не найден"
                
                current_balance = str(current['balance'])
                
                try:
                    current_dec = Decimal(current_balance.replace(' ', ''))
                    start_dec = Decimal(START_BONUS)
                    new_dec = current_dec + start_dec
                    new_balance = str(new_dec)
                except Exception as e:
                    logger.error(f"Ошибка при начислении стартового бонуса {user_id}: {e}")
                    return False, "❌ Ошибка при начислении"
                
                cursor.execute('UPDATE users SET balance = ? WHERE user_id = ?', (new_balance, user_id))
                conn.commit()
                
                self.add_transaction({
                    'to_id': user_id,
                    'amount': START_BONUS,
                    'type': 'start_bonus'
                })
                
                self.top_cache = []
                
                logger.info(f"🎁 Стартовый бонус {START_BONUS} выдан {user_id}")
                return True, "✅ Стартовый бонус получен"
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (give_start_bonus) для {user_id}: {e}")
                return False, "❌ Ошибка базы данных"
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка при выдаче стартового бонуса"

    def transfer(self, from_id: int, to_id: int, amount, chat_id: int = None) -> Tuple[bool, str]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                amount_str = str(amount)
                
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (from_id,))
                from_result = cursor.fetchone()
                if not from_result:
                    return False, "❌ Отправитель не найден"
                
                from_balance = str(from_result['balance']).replace(' ', '')
                amount_clean = amount_str.replace(' ', '')
                
                try:
                    if Decimal(from_balance) < Decimal(amount_clean):
                        return False, "❌ Недостаточно средств"
                except Exception as e:
                    logger.error(f"Ошибка при проверке баланса: {e}")
                    return False, "❌ Ошибка при проверке баланса"
                
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (to_id,))
                to_result = cursor.fetchone()
                
                try:
                    from_dec = Decimal(from_balance)
                    amount_dec = Decimal(amount_clean)
                    new_from = str(from_dec - amount_dec)
                    
                    if to_result:
                        to_balance = str(to_result['balance']).replace(' ', '')
                        to_dec = Decimal(to_balance)
                    else:
                        to_dec = Decimal('0')
                    
                    new_to = str(to_dec + amount_dec)
                except Exception as e:
                    logger.error(f"Ошибка при вычислении баланса: {e}")
                    return False, f"❌ Ошибка при вычислении баланса"
                
                cursor.execute('UPDATE users SET balance = ? WHERE user_id = ?', (new_from, from_id))
                
                if to_result:
                    cursor.execute('UPDATE users SET balance = ? WHERE user_id = ?', (new_to, to_id))
                else:
                    cursor.execute('INSERT INTO users (user_id, balance) VALUES (?, ?)', (to_id, new_to))
                
                conn.commit()
                
                self.add_transaction({
                    'from_id': from_id,
                    'to_id': to_id,
                    'amount': amount_str,
                    'type': 'transfer',
                    'chat_id': chat_id
                })
                
                self.top_cache = []
                
                logger.info(f"💸 Перевод {amount_str} от {from_id} к {to_id}")
                return True, f"✅ Перевод выполнен"
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (transfer): {e}")
                return False, "❌ Ошибка базы данных, попробуйте позже"
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка при переводе"

    # ====== ТРАНЗАКЦИИ ======
    
    def add_transaction(self, transaction: dict) -> bool:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                tx_hash = f"{transaction.get('from_id', '')}_{transaction.get('to_id', '')}_{transaction.get('amount')}_{int(time.time())}"
                
                cursor.execute('''
                    INSERT INTO transactions (from_id, to_id, amount, type, chat_id, comment, transaction_hash)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (
                    transaction.get('from_id'),
                    transaction.get('to_id'),
                    transaction.get('amount'),
                    transaction.get('type'),
                    transaction.get('chat_id'),
                    transaction.get('comment'),
                    tx_hash
                ))
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                logger.warning(f"Попытка добавить дубликат транзакции: {tx_hash}")
                return False
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (add_transaction): {e}")
                return False
            finally:
                if conn:
                    conn.close()
        return False

    def get_history(self, user_id: int, limit: int = 20) -> List[dict]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT * FROM transactions 
                    WHERE from_id = ? OR to_id = ?
                    ORDER BY created_at DESC LIMIT ?
                ''', (user_id, user_id, limit))
                transactions = [dict(row) for row in cursor.fetchall()]
                return transactions
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_history) для {user_id}: {e}")
                return []
            finally:
                if conn:
                    conn.close()
        return []

    def cleanup_old_transactions(self) -> int:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cleanup_date = (datetime.now() - timedelta(days=TRANSACTION_CLEANUP_DAYS)).isoformat()
            cursor.execute('DELETE FROM transactions WHERE created_at < ?', (cleanup_date,))
            deleted = cursor.rowcount
            conn.commit()
            if deleted > 0:
                logger.info(f"🧹 Очищено {deleted} старых транзакций")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка при очистке транзакций: {e}")
            return 0
        finally:
            if conn:
                conn.close()

    # ====== ПРОМОКОДЫ ======
    
    def create_promocode(self, code: str, amount: str, max_uses: int = 1) -> Tuple[bool, str, dict]:
        code = code.upper().strip()
        
        if not code:
            return False, "❌ Код не может быть пустым", {}
        
        try:
            amount_decimal = Decimal(amount.replace(' ', ''))
            if amount_decimal <= 0:
                return False, "❌ Сумма должна быть положительной", {}
        except:
            return False, "❌ Некорректная сумма", {}
        
        if max_uses < 0:
            return False, "❌ Количество использований не может быть отрицательным", {}
        
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT * FROM promocodes WHERE code = ?', (code,))
                if cursor.fetchone():
                    return False, "❌ Промокод с таким кодом уже существует", {}
                
                cursor.execute('''
                    INSERT INTO promocodes (code, amount, max_uses)
                    VALUES (?, ?, ?)
                ''', (code, amount, max_uses))
                conn.commit()
                
                cursor.execute('SELECT * FROM promocodes WHERE code = ?', (code,))
                promocode = dict(cursor.fetchone())
                logger.info(f"🎫 Создан промокод {code} на {amount} GRAM")
                return True, "✅ Промокод создан", promocode
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (create_promocode): {e}")
                return False, "❌ Ошибка базы данных", {}
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка при создании промокода", {}

    def get_promocode(self, code: str) -> Optional[dict]:
        code = code.upper().strip()
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT * FROM promocodes WHERE code = ?', (code,))
                promocode = cursor.fetchone()
                return dict(promocode) if promocode else None
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_promocode): {e}")
                return None
            finally:
                if conn:
                    conn.close()
        return None

    def use_promocode(self, user_id: int, code: str) -> Tuple[bool, str, str]:
        conn = None
        for attempt in range(3):
            try:
                code = code.upper().strip()
                conn = self.get_connection()
                cursor = conn.cursor()
                
                cursor.execute('SELECT * FROM promocodes WHERE code = ?', (code,))
                promocode = cursor.fetchone()
                
                if not promocode:
                    return False, "❌ Промокод не найден", "0"
                
                promocode = dict(promocode)
                
                if not promocode.get('active', 0):
                    return False, "❌ Промокод неактивен", "0"
                
                if promocode.get('max_uses', 0) > 0 and promocode.get('uses', 0) >= promocode['max_uses']:
                    return False, "❌ Промокод больше недействителен", "0"
                
                cursor.execute('SELECT used_promocodes FROM users WHERE user_id = ?', (user_id,))
                user = cursor.fetchone()
                
                if not user:
                    cursor.execute('''
                        INSERT INTO users (user_id, balance, used_promocodes)
                        VALUES (?, '0', ?)
                    ''', (user_id, json.dumps([])))
                    used = []
                else:
                    try:
                        used = json.loads(user['used_promocodes']) if user['used_promocodes'] else []
                    except:
                        used = []
                
                if code in used:
                    return False, "❌ Вы уже использовали этот промокод", "0"
                
                cursor.execute('SELECT balance FROM users WHERE user_id = ?', (user_id,))
                current = cursor.fetchone()
                current_balance = str(current['balance']) if current and current['balance'] else '0'
                
                try:
                    from decimal import Decimal
                    current_dec = Decimal(str(current_balance).replace(' ', ''))
                    promo_dec = Decimal(str(promocode['amount']).replace(' ', ''))
                    new_dec = current_dec + promo_dec
                    new_balance = str(new_dec)
                except Exception as e:
                    logger.error(f"Ошибка при начислении промокода: {e}")
                    return False, "❌ Ошибка при начислении", "0"
                
                cursor.execute('UPDATE users SET balance = ? WHERE user_id = ?', (new_balance, user_id))
                
                used.append(code)
                cursor.execute('UPDATE users SET used_promocodes = ? WHERE user_id = ?',
                              (json.dumps(used), user_id))
                
                cursor.execute('UPDATE promocodes SET uses = uses + 1 WHERE code = ?', (code,))
                
                if promocode['max_uses'] > 0 and promocode['uses'] + 1 >= promocode['max_uses']:
                    cursor.execute('UPDATE promocodes SET active = 0 WHERE code = ?', (code,))
                
                conn.commit()
                
                self.add_transaction({
                    'to_id': user_id,
                    'amount': promocode['amount'],
                    'type': 'promocode',
                    'comment': f"Промокод {code}"
                })
                
                self.top_cache = []
                
                logger.info(f"🎫 Пользователь {user_id} активировал промокод {code}")
                return True, f"✅ Промокод активирован! Получено {format_number(promocode['amount'])} GRAM", promocode['amount']
                
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (use_promocode): {e}")
                return False, "❌ Ошибка базы данных", "0"
            except Exception as e:
                logger.error(f"Критическая ошибка в use_promocode: {e}")
                return False, "❌ Произошла ошибка при активации промокода", "0"
            finally:
                if conn:
                    conn.close()
        return False, "❌ Ошибка базы данных", "0"

    def get_all_promocodes(self) -> List[dict]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT * FROM promocodes ORDER BY created_at DESC')
                promocodes = [dict(row) for row in cursor.fetchall()]
                return promocodes
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (get_all_promocodes): {e}")
                return []
            finally:
                if conn:
                    conn.close()
        return []

    # ====== МЕТОДЫ ДЛЯ ШКАТУЛОК ======
    def start_box_game(self, user_id: int, chat_id: int, bet) -> bool:
        conn = None
        try:
            bet_str = str(bet)
            gold_box = random.randint(1, 3)
            now = datetime.now().isoformat()
            conn = self.get_connection()
            cursor = conn.cursor()
            
            cursor.execute('DELETE FROM box_games WHERE user_id = ?', (user_id,))
            cursor.execute('''
                INSERT INTO box_games (user_id, chat_id, bet, gold_box, opened_boxes, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, chat_id, bet_str, gold_box, json.dumps([]), 'active', now))
            
            conn.commit()
            logger.info(f"📦 Игра в шкатулки начата: {user_id} (ставка {bet_str})")
            return True
        except Exception as e:
            logger.error(f"❌ Ошибка создания игры в шкатулки: {e}")
            return False
        finally:
            if conn:
                conn.close()

    def get_box_game(self, user_id: int) -> Optional[dict]:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM box_games WHERE user_id = ?', (user_id,))
            game = cursor.fetchone()
            
            if game:
                game_dict = dict(game)
                if game_dict['opened_boxes']:
                    try:
                        game_dict['opened_boxes'] = json.loads(game_dict['opened_boxes'])
                    except:
                        game_dict['opened_boxes'] = []
                else:
                    game_dict['opened_boxes'] = []
                return game_dict
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка получения игры в шкатулки: {e}")
            return None
        finally:
            if conn:
                conn.close()

    def open_box(self, user_id: int, box_num: int) -> dict:
        conn = None
        try:
            game = self.get_box_game(user_id)
            if not game:
                return {'status': 'error', 'message': 'Игра не найдена'}
            
            if game.get('status') != 'active':
                return {'status': 'error', 'message': 'Игра уже завершена'}
            
            if box_num in game['opened_boxes']:
                return {'status': 'error', 'message': 'Шкатулка уже открыта'}
            
            game['opened_boxes'].append(box_num)
            
            conn = self.get_connection()
            cursor = conn.cursor()
            
            if game['gold_box'] == box_num:
                try:
                    bet_dec = Decimal(str(game['bet']).replace(' ', ''))
                    win_amount = str(int(bet_dec * Decimal('1.5')))
                except Exception as e:
                    logger.error(f"Ошибка расчета выигрыша: {e}")
                    win_amount = game['bet']
                
                success, msg, new_balance = self.update_balance(user_id, win_amount)
                if not success:
                    return {'status': 'error', 'message': msg}
                
                self.add_transaction({
                    'to_id': user_id,
                    'amount': win_amount,
                    'type': 'box_win',
                    'chat_id': game['chat_id']
                })
                
                cursor.execute('DELETE FROM box_games WHERE user_id = ?', (user_id,))
                conn.commit()
                
                return {
                    'status': 'win',
                    'amount': win_amount,
                    'bet': game['bet'],
                    'new_balance': new_balance
                }
            else:
                cursor.execute('''
                    UPDATE box_games SET opened_boxes = ? WHERE user_id = ?
                ''', (json.dumps(game['opened_boxes']), user_id))
                conn.commit()
                
                if len(game['opened_boxes']) >= 3:
                    cursor.execute('DELETE FROM box_games WHERE user_id = ?', (user_id,))
                    conn.commit()
                    return {
                        'status': 'lost',
                        'bet': game['bet']
                    }
                
                remaining = 3 - len(game['opened_boxes'])
                
                return {
                    'status': 'continue',
                    'opened': game['opened_boxes'],
                    'remaining': remaining
                }
        except Exception as e:
            logger.error(f"❌ Ошибка открытия шкатулки: {e}")
            return {'status': 'error', 'message': 'Ошибка игры'}
        finally:
            if conn:
                conn.close()

    def end_box_game(self, user_id: int):
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('DELETE FROM box_games WHERE user_id = ?', (user_id,))
            conn.commit()
        except Exception as e:
            logger.error(f"Ошибка удаления игры в шкатулки: {e}")
        finally:
            if conn:
                conn.close()

    # ====== МЕТОДЫ ДЛЯ БОНУСНЫХ КЕЙСОВ ======
    
    def can_get_bonus_case(self, user_id: int) -> Tuple[bool, Optional[datetime]]:
        conn = None
        for attempt in range(3):
            try:
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('SELECT last_bonus FROM bonus_cases WHERE user_id = ?', (user_id,))
                result = cursor.fetchone()
                
                if not result or not result['last_bonus']:
                    return True, None
                
                last_bonus = datetime.fromisoformat(result['last_bonus'])
                next_bonus = last_bonus + timedelta(minutes=30)
                now = datetime.now()
                
                return now >= next_bonus, next_bonus
            except sqlite3.OperationalError as e:
                if "locked" in str(e) and attempt < 2:
                    time.sleep(0.1)
                    continue
                logger.error(f"Ошибка БД (can_get_bonus_case) для {user_id}: {e}")
                return False, None
            finally:
                if conn:
                    conn.close()
        return False, None

    def get_random_skin(self, case_type: str, base_price: str) -> dict:
        rarities = [
            {"name": "💩 Шлак", "mult": 0.1, "chance": 40},
            {"name": "🔹 Бюджетный", "mult": 0.3, "chance": 30},
            {"name": "🔸 Норм", "mult": 0.6, "chance": 15},
            {"name": "🔶 Редкий", "mult": 1.0, "chance": 8},
            {"name": "🔷 Легендарный", "mult": 1.8, "chance": 4},
            {"name": "💎 Мифический", "mult": 3.0, "chance": 2},
            {"name": "👑 Немыслимый", "mult": 5.0, "chance": 1},
        ]
        
        skin_names = [
            "AK-47", "M4A4", "AWP", "Desert Eagle", "USP-S", "Glock-18",
            "SSG 08", "P250", "FAMAS", "Galil AR", "MP9", "MAC-10",
            "P90", "UMP-45", "Zeus x27", "Bayonet", "Karambit", "M9 Bayonet",
            "Butterfly Knife", "Falchion Knife", "Shadow Daggers", "Gut Knife",
            "Glove", "Sticker", "Graffiti", "Pin", "Agent", "Music Kit"
        ]
        
        skin_styles = [
            "Asiimov", "Dragon Lore", "Fire Serpent", "Redline", "Hyper Beast",
            "Neon Rider", "Printstream", "Fade", "Gamma Doppler", "Emerald",
            "Ruby", "Sapphire", "Black Pearl", "Marble Fade", "Tiger Tooth",
            "Doppler", "Phase 1", "Phase 2", "Phase 3", "Phase 4", "Slaughter",
            "Crimson Web", "Night", "Blue Gem", "Case Hardened"
        ]
        
        rand = random.randint(1, 100)
        cumulative = 0
        selected_rarity = rarities[0]
        for rarity in rarities:
            cumulative += rarity['chance']
            if rand <= cumulative:
                selected_rarity = rarity
                break
        
        try:
            base = int(Decimal(base_price))
            price = int(base * selected_rarity['mult'] * random.uniform(0.8, 1.2))
            price = max(1, price)
        except:
            price = 1
        
        name = f"{random.choice(skin_names)} | {random.choice(skin_styles)}"
        
        return {
            'name': name,
            'rarity': selected_rarity['name'],
            'price': str(price)
        }

    def open_bonus_case(self, user_id: int) -> dict:
        conn = None
        try:
            skin = self.get_random_skin('bonus', '10000')
            
            conn = self.get_connection()
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT INTO skins (user_id, name, rarity, price, case_type)
                VALUES (?, ?, ?, ?, ?)
            ''', (user_id, skin['name'], skin['rarity'], skin['price'], 'bonus'))
            
            cursor.execute('''
                INSERT OR REPLACE INTO bonus_cases (user_id, last_bonus)
                VALUES (?, ?)
            ''', (user_id, datetime.now().isoformat()))
            
            conn.commit()
            
            return {
                'status': 'success',
                'skin': skin
            }
        except Exception as e:
            logger.error(f"❌ Ошибка открытия бонусного кейса: {e}")
            return {'status': 'error', 'message': 'Ошибка открытия кейса'}
        finally:
            if conn:
                conn.close()

    def open_paid_case(self, user_id: int, case_type: str, price: str) -> dict:
        valid_types = ['bomzh', 'voin', 'legend', 'mythic']
        if case_type not in valid_types:
            return {'status': 'error', 'message': 'Неверный тип кейса'}
        
        try:
            balance = self.get_balance(user_id)
            try:
                if Decimal(balance) < Decimal(price):
                    return {'status': 'error', 'message': 'Недостаточно средств'}
            except:
                return {'status': 'error', 'message': 'Ошибка при проверке баланса'}
            
            success, msg, new_balance = self.update_balance(user_id, '-' + price)
            if not success:
                return {'status': 'error', 'message': msg}
            
            multipliers = {
                'bomzh': {'min': 0.5, 'max': 2.0},
                'voin': {'min': 1.0, 'max': 3.0},
                'legend': {'min': 2.0, 'max': 5.0},
                'mythic': {'min': 3.0, 'max': 8.0}
            }
            
            mult = multipliers.get(case_type, {'min': 0.5, 'max': 1.5})
            multiplier = random.uniform(mult['min'], mult['max'])
            
            skin = self.get_random_skin(case_type, str(int(Decimal(price) * Decimal(multiplier))))
            
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO skins (user_id, name, rarity, price, case_type)
                VALUES (?, ?, ?, ?, ?)
            ''', (user_id, skin['name'], skin['rarity'], skin['price'], case_type))
            conn.commit()
            conn.close()
            
            return {
                'status': 'success',
                'skin': skin,
                'price': price,
                'new_balance': new_balance
            }
        except Exception as e:
            logger.error(f"❌ Ошибка открытия платного кейса: {e}")
            return {'status': 'error', 'message': 'Ошибка открытия кейса'}

    def open_multiple_cases(self, user_id: int, case_type: str, count: int) -> dict:
        if count > MAX_CASES_PER_OPEN:
            return {'status': 'error', 'message': f'Максимум {MAX_CASES_PER_OPEN} кейсов за раз'}
        
        valid_types = ['bomzh', 'voin', 'legend', 'mythic']
        if case_type not in valid_types:
            return {'status': 'error', 'message': 'Неверный тип кейса'}
        
        try:
            prices = {
                'bomzh': '50000',
                'voin': '200000',
                'legend': '1000000',
                'mythic': '5000000'
            }
            
            price_per_case = prices[case_type]
            total_price = str(int(Decimal(price_per_case) * count))
            
            balance = self.get_balance(user_id)
            if Decimal(balance) < Decimal(total_price):
                return {'status': 'error', 'message': f'Недостаточно средств. Нужно {format_number(total_price)} GRAM'}
            
            success, msg, new_balance = self.update_balance(user_id, '-' + total_price)
            if not success:
                return {'status': 'error', 'message': msg}
            
            skins = []
            total_value = Decimal('0')
            
            for i in range(count):
                multipliers = {
                    'bomzh': {'min': 0.5, 'max': 2.0},
                    'voin': {'min': 1.0, 'max': 3.0},
                    'legend': {'min': 2.0, 'max': 5.0},
                    'mythic': {'min': 3.0, 'max': 8.0}
                }
                
                mult = multipliers.get(case_type, {'min': 0.5, 'max': 1.5})
                multiplier = random.uniform(mult['min'], mult['max'])
                
                skin = self.get_random_skin(case_type, str(int(Decimal(price_per_case) * Decimal(multiplier))))
                skins.append(skin)
                
                try:
                    total_value += Decimal(str(skin['price']).replace(' ', ''))
                except:
                    pass
                
                conn = self.get_connection()
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO skins (user_id, name, rarity, price, case_type)
                    VALUES (?, ?, ?, ?, ?)
                ''', (user_id, skin['name'], skin['rarity'], skin['price'], case_type))
                conn.commit()
                conn.close()
            
            return {
                'status': 'success',
                'skins': skins,
                'count': count,
                'total_price': total_price,
                'total_value': str(total_value),
                'new_balance': new_balance
            }
        except Exception as e:
            logger.error(f"❌ Ошибка открытия нескольких кейсов: {e}")
            return {'status': 'error', 'message': 'Ошибка открытия кейсов'}

    def sell_skin(self, user_id: int, skin_id: int) -> dict:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            
            cursor.execute('SELECT * FROM skins WHERE id = ? AND user_id = ?', (skin_id, user_id))
            skin = cursor.fetchone()
            
            if not skin:
                return {'status': 'error', 'message': 'Скин не найден'}
            
            skin = dict(skin)
            
            success, msg, new_balance = self.update_balance(user_id, skin['price'])
            if not success:
                return {'status': 'error', 'message': msg}
            
            cursor.execute('DELETE FROM skins WHERE id = ?', (skin_id,))
            conn.commit()
            
            self.add_transaction({
                'to_id': user_id,
                'amount': skin['price'],
                'type': 'skin_sale',
                'comment': f"Продажа: {skin['name']}"
            })
            
            return {
                'status': 'success',
                'amount': skin['price'],
                'skin_name': skin['name'],
                'new_balance': new_balance
            }
        except Exception as e:
            logger.error(f"❌ Ошибка продажи скина: {e}")
            return {'status': 'error', 'message': 'Ошибка продажи'}
        finally:
            if conn:
                conn.close()

    def sell_all_skins(self, user_id: int) -> dict:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            
            cursor.execute('SELECT * FROM skins WHERE user_id = ?', (user_id,))
            skins = cursor.fetchall()
            
            if not skins:
                return {'status': 'error', 'message': 'У вас нет скинов'}
            
            total_amount = Decimal('0')
            skins_count = len(skins)
            skins_list = []
            total_value_by_rarity = {}
            
            for skin in skins:
                skin = dict(skin)
                try:
                    price = Decimal(str(skin['price']).replace(' ', ''))
                    total_amount += price
                    skins_list.append(skin['name'])
                    
                    rarity = skin['rarity']
                    if rarity not in total_value_by_rarity:
                        total_value_by_rarity[rarity] = {'count': 0, 'total': Decimal('0')}
                    total_value_by_rarity[rarity]['count'] += 1
                    total_value_by_rarity[rarity]['total'] += price
                except:
                    pass
            
            success, msg, new_balance = self.update_balance(user_id, str(total_amount))
            if not success:
                return {'status': 'error', 'message': msg}
            
            cursor.execute('DELETE FROM skins WHERE user_id = ?', (user_id,))
            conn.commit()
            
            self.add_transaction({
                'to_id': user_id,
                'amount': str(total_amount),
                'type': 'skin_sale',
                'comment': f"Массовая продажа {skins_count} скинов"
            })
            
            logger.info(f"💰 Пользователь {user_id} продал все скины ({skins_count} шт.)")
            
            return {
                'status': 'success',
                'amount': str(total_amount),
                'count': skins_count,
                'skins': skins_list[:10],
                'rarity_stats': total_value_by_rarity,
                'new_balance': new_balance
            }
        except Exception as e:
            logger.error(f"❌ Ошибка массовой продажи скинов: {e}")
            return {'status': 'error', 'message': 'Ошибка при продаже скинов'}
        finally:
            if conn:
                conn.close()

    def get_user_skins(self, user_id: int) -> List[dict]:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM skins WHERE user_id = ? ORDER BY CAST(price AS INTEGER) DESC', (user_id,))
            skins = [dict(row) for row in cursor.fetchall()]
            return skins
        except Exception as e:
            logger.error(f"❌ Ошибка получения скинов: {e}")
            return []
        finally:
            if conn:
                conn.close()

    # ====== ПРОВЕРКА АКТИВНЫХ ИГР ======
    def has_active_game(self, user_id: int) -> Tuple[bool, str]:
        try:
            mines_game = self.get_mines_game(user_id)
            if mines_game and mines_game.get('status') == 'active':
                return True, "мины"
            
            secret_game = self.get_secret_room(user_id)
            if secret_game and secret_game.get('status') == 'active':
                return True, "тайную комнату"
            
            box_game = self.get_box_game(user_id)
            if box_game and box_game.get('status') == 'active':
                return True, "шкатулки"
            
            return False, ""
        except Exception as e:
            logger.error(f"Ошибка проверки активных игр для {user_id}: {e}")
            return False, ""
    
    # ====== ИГРЫ В МИНЫ ======
    
    def start_mines_game(self, user_id: int, chat_id: int, bet, mines_positions: List[int]) -> bool:
        conn = None
        try:
            bet_str = str(bet)
            now = datetime.now().isoformat()
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('DELETE FROM mines_games WHERE user_id = ?', (user_id,))
            cursor.execute('''
                INSERT INTO mines_games (user_id, chat_id, bet, current_win, mines_positions, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, chat_id, bet_str, bet_str, json.dumps(mines_positions), 'active', now))
            conn.commit()
            logger.info(f"💣 Игра в мины начата: {user_id} (ставка {bet_str})")
            return True
        except Exception as e:
            logger.error(f"❌ Ошибка создания игры: {e}")
            return False
        finally:
            if conn:
                conn.close()

    def get_mines_game(self, user_id: int) -> Optional[dict]:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM mines_games WHERE user_id = ?', (user_id,))
            game = cursor.fetchone()
            
            if game:
                game_dict = dict(game)
                game_dict['mines_positions'] = json.loads(game_dict['mines_positions'])
                game_dict['opened_cells'] = json.loads(game_dict['opened_cells'])
                return game_dict
            return None
        except Exception as e:
            logger.error(f"Ошибка получения игры в мины для {user_id}: {e}")
            return None
        finally:
            if conn:
                conn.close()

    def open_cell(self, user_id: int, cell: int) -> dict:
        conn = None
        try:
            game = self.get_mines_game(user_id)
            if not game:
                return {'status': 'error', 'message': 'Игра не найдена'}
            
            if game.get('status') != 'active':
                return {'status': 'error', 'message': 'Игра уже завершена'}
            
            if cell in game['opened_cells']:
                return {'status': 'error', 'message': 'Клетка уже открыта'}
            
            conn = self.get_connection()
            cursor = conn.cursor()
            
            if cell in game['mines_positions']:
                cursor.execute('UPDATE mines_games SET status = ? WHERE user_id = ?', ('lost', user_id))
                conn.commit()
                return {
                    'status': 'lost',
                    'mines_positions': game['mines_positions'],
                    'opened_cells': game['opened_cells'],
                    'bet': game['bet']
                }
            
            game['opened_cells'].append(cell)
            
            try:
                current_win = Decimal(str(game['current_win']).replace(' ', ''))
                multiplier = Decimal('1.2')
                new_win_dec = current_win * multiplier
                if new_win_dec == new_win_dec.to_integral():
                    new_win = str(int(new_win_dec))
                else:
                    new_win = str(new_win_dec)
            except Exception as e:
                logger.error(f"Ошибка расчета выигрыша: {e}")
                new_win = game['current_win']
            
            cursor.execute('''
                UPDATE mines_games 
                SET opened_cells = ?, current_win = ? 
                WHERE user_id = ?
            ''', (json.dumps(game['opened_cells']), new_win, user_id))
            conn.commit()
            
            safe_cells = [i for i in range(25) if i not in game['mines_positions']]
            if len(game['opened_cells']) == len(safe_cells):
                success, msg, new_balance = self.update_balance(user_id, new_win)
                if not success:
                    return {'status': 'error', 'message': msg}
                
                self.add_transaction({
                    'to_id': user_id,
                    'amount': new_win,
                    'type': 'mines_win'
                })
                cursor.execute('UPDATE mines_games SET status = ? WHERE user_id = ?', ('won', user_id))
                conn.commit()
                return {
                    'status': 'win',
                    'amount': new_win,
                    'mines_positions': game['mines_positions'],
                    'opened_cells': game['opened_cells'],
                    'new_balance': new_balance
                }
            
            return {
                'status': 'continue',
                'current_win': new_win,
                'opened_cells': game['opened_cells'],
                'bet': game['bet']
            }
        except Exception as e:
            logger.error(f"❌ Ошибка открытия клетки: {e}")
            return {'status': 'error', 'message': 'Ошибка игры'}
        finally:
            if conn:
                conn.close()

    def take_win(self, user_id: int) -> dict:
        conn = None
        try:
            game = self.get_mines_game(user_id)
            if not game:
                return {'status': 'error', 'message': 'Игра не найдена или уже завершена'}
            
            if game.get('status') != 'active':
                return {'status': 'error', 'message': 'Игра уже завершена'}
            
            win_amount = game['current_win']
            mines_positions = game['mines_positions']
            opened_cells = game['opened_cells']
            
            success, msg, new_balance = self.update_balance(user_id, win_amount)
            if not success:
                return {'status': 'error', 'message': msg}
            
            self.add_transaction({
                'to_id': user_id,
                'amount': win_amount,
                'type': 'mines_win'
            })
            
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('UPDATE mines_games SET status = ? WHERE user_id = ?', ('taken', user_id))
            conn.commit()
            
            logger.info(f"💰 Игрок {user_id} забрал выигрыш {win_amount}")
            
            return {
                'status': 'taken',
                'amount': win_amount,
                'mines_positions': mines_positions,
                'opened_cells': opened_cells,
                'new_balance': new_balance
            }
        except Exception as e:
            logger.error(f"❌ Ошибка при заборе выигрыша: {e}")
            return {'status': 'error', 'message': 'Ошибка при заборе выигрыша'}
        finally:
            if conn:
                conn.close()

    def end_mines_game(self, user_id: int):
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('DELETE FROM mines_games WHERE user_id = ?', (user_id,))
            conn.commit()
        except Exception as e:
            logger.error(f"Ошибка удаления игры в мины: {e}")
        finally:
            if conn:
                conn.close()

    # ====== МЕТОДЫ ДЛЯ ТАЙНОЙ КОМНАТЫ ======
    
    def start_secret_room(self, user_id: int, chat_id: int, bet: str) -> bool:
        conn = None
        try:
            doors = [1, 2, 3, 4, 5, 6]
            treasure_doors = random.sample(doors, 3)
            remaining_doors = [d for d in doors if d not in treasure_doors]
            monster_doors = random.sample(remaining_doors, 2)
            empty_doors = [d for d in doors if d not in treasure_doors and d not in monster_doors]
            now = datetime.now().isoformat()

            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO secret_room_games 
                (user_id, chat_id, bet, current_win, treasure_doors, monster_doors, empty_doors, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (user_id, chat_id, bet, bet, 
                  json.dumps(treasure_doors), json.dumps(monster_doors), json.dumps(empty_doors), 'active', now))
            conn.commit()
            
            logger.info(f"🔮 Игра в тайную комнату начата: {user_id} (ставка {bet})")
            return True
        except Exception as e:
            logger.error(f"❌ Ошибка создания игры: {e}")
            return False
        finally:
            if conn:
                conn.close()

    def get_secret_room(self, user_id: int) -> Optional[dict]:
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT * FROM secret_room_games WHERE user_id = ?', (user_id,))
            game = cursor.fetchone()
            
            if game:
                game = dict(game)
                game['treasure_doors'] = json.loads(game['treasure_doors'])
                game['monster_doors'] = json.loads(game['monster_doors'])
                game['empty_doors'] = json.loads(game['empty_doors'])
                game['opened_doors'] = json.loads(game['opened_doors'])
                return game
            return None
        except Exception as e:
            logger.error(f"❌ Ошибка получения игры: {e}")
            return None
        finally:
            if conn:
                conn.close()

    def open_secret_door(self, user_id: int, door: int) -> dict:
        conn = None
        try:
            game = self.get_secret_room(user_id)
            if not game:
                return {'status': 'error', 'message': 'Игра не найдена'}
            
            if game.get('status') != 'active':
                return {'status': 'error', 'message': 'Игра уже завершена'}
            
            if door in game['opened_doors']:
                return {'status': 'error', 'message': 'Эта дверь уже открыта'}
            
            game['opened_doors'].append(door)
            game['doors_count'] += 1
            
            conn = self.get_connection()
            cursor = conn.cursor()
            
            if door in game['monster_doors']:
                cursor.execute('UPDATE secret_room_games SET status = ? WHERE user_id = ?', ('lost', user_id))
                conn.commit()
                return {
                    'status': 'lost',
                    'treasure_doors': game['treasure_doors'],
                    'monster_doors': game['monster_doors'],
                    'empty_doors': game['empty_doors'],
                    'opened_doors': game['opened_doors'],
                    'bet': game['bet'],
                    'doors_count': game['doors_count']
                }
            
            elif door in game['treasure_doors']:
                game['treasures_found'] += 1
                game['multiplier'] *= 1.5
                try:
                    bet_dec = Decimal(game['bet'].replace(' ', ''))
                    game['current_win'] = str(int(bet_dec * Decimal(game['multiplier'])))
                except:
                    pass
                
                cursor.execute('''
                    UPDATE secret_room_games 
                    SET opened_doors = ?, doors_count = ?, treasures_found = ?, 
                        multiplier = ?, current_win = ?
                    WHERE user_id = ?
                ''', (json.dumps(game['opened_doors']), game['doors_count'], 
                      game['treasures_found'], game['multiplier'], game['current_win'], user_id))
                conn.commit()
                
                if game['treasures_found'] == 3:
                    success, msg, new_balance = self.update_balance(user_id, game['current_win'])
                    if not success:
                        return {'status': 'error', 'message': msg}
                    
                    self.add_transaction({
                        'to_id': user_id,
                        'amount': game['current_win'],
                        'type': 'secret_room_win'
                    })
                    cursor.execute('UPDATE secret_room_games SET status = ? WHERE user_id = ?', ('won', user_id))
                    conn.commit()
                    return {
                        'status': 'win',
                        'amount': game['current_win'],
                        'treasure_doors': game['treasure_doors'],
                        'monster_doors': game['monster_doors'],
                        'empty_doors': game['empty_doors'],
                        'opened_doors': game['opened_doors'],
                        'doors_count': game['doors_count'],
                        'new_balance': new_balance
                    }
                
                return {
                    'status': 'treasure',
                    'current_win': game['current_win'],
                    'opened_doors': game['opened_doors'],
                    'treasures_found': game['treasures_found'],
                    'doors_count': game['doors_count'],
                    'remaining': 3 - game['treasures_found']
                }
            
            else:
                cursor.execute('''
                    UPDATE secret_room_games 
                    SET opened_doors = ?, doors_count = ?
                    WHERE user_id = ?
                ''', (json.dumps(game['opened_doors']), game['doors_count'], user_id))
                conn.commit()
                
                return {
                    'status': 'empty',
                    'current_win': game['current_win'],
                    'opened_doors': game['opened_doors'],
                    'treasures_found': game['treasures_found'],
                    'doors_count': game['doors_count'],
                    'remaining': 3 - game['treasures_found']
                }
        except Exception as e:
            logger.error(f"❌ Ошибка открытия двери: {e}")
            return {'status': 'error', 'message': 'Ошибка игры'}
        finally:
            if conn:
                conn.close()

    def cancel_secret_room(self, user_id: int) -> dict:
        conn = None
        try:
            game = self.get_secret_room(user_id)
            if not game:
                return {'status': 'error', 'message': 'Игра не найдена'}
            
            if game.get('status') != 'active':
                return {'status': 'error', 'message': 'Игра уже завершена'}
            
            success, msg, new_balance = self.update_balance(user_id, game['bet'])
            if not success:
                return {'status': 'error', 'message': msg}
            
            self.add_transaction({
                'to_id': user_id,
                'amount': game['bet'],
                'type': 'secret_room_cancel'
            })
            
            conn = self.get_connection()
            cursor = conn.cursor()
            cursor.execute('DELETE FROM secret_room_games WHERE user_id = ?', (user_id,))
            conn.commit()
            
            return {
                'status': 'cancelled',
                'amount': game['bet'],
                'new_balance': new_balance
            }
        except Exception as e:
            logger.error(f"❌ Ошибка отмены игры: {e}")
            return {'status': 'error', 'message': 'Ошибка отмены игры'}
        finally:
            if conn:
                conn.close()

    # ====== МЕТОД ДЛЯ АВТОЗАВЕРШЕНИЯ СТАРЫХ ИГР ======
    def cleanup_old_games(self):
        """Удаляет игры старше 5 минут и возвращает ставки"""
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()
            
            timeout_ago = (datetime.now() - timedelta(minutes=GAME_TIMEOUT_MINUTES)).isoformat()
            deleted_count = 0
            
            cursor.execute('SELECT * FROM mines_games WHERE created_at < ? AND status = ?', (timeout_ago, 'active'))
            old_mines = cursor.fetchall()
            for game in old_mines:
                game = dict(game)
                self.update_balance(game['user_id'], game['bet'])
                self.add_transaction({
                    'to_id': game['user_id'],
                    'amount': game['bet'],
                    'type': 'game_timeout',
                    'comment': 'Автовозврат (игра устарела)'
                })
                logger.info(f"⏰ Игра в мины пользователя {game['user_id']} удалена по таймауту")
                deleted_count += 1
            
            cursor.execute('DELETE FROM mines_games WHERE created_at < ? AND status = ?', (timeout_ago, 'active'))
            
            cursor.execute('SELECT * FROM box_games WHERE created_at < ? AND status = ?', (timeout_ago, 'active'))
            old_boxes = cursor.fetchall()
            for game in old_boxes:
                game = dict(game)
                self.update_balance(game['user_id'], game['bet'])
                self.add_transaction({
                    'to_id': game['user_id'],
                    'amount': game['bet'],
                    'type': 'game_timeout',
                    'comment': 'Автовозврат (игра устарела)'
                })
                logger.info(f"⏰ Игра в шкатулки пользователя {game['user_id']} удалена по таймауту")
                deleted_count += 1
            
            cursor.execute('DELETE FROM box_games WHERE created_at < ? AND status = ?', (timeout_ago, 'active'))
            
            cursor.execute('SELECT * FROM secret_room_games WHERE created_at < ? AND status = ?', (timeout_ago, 'active'))
            old_secret = cursor.fetchall()
            for game in old_secret:
                game = dict(game)
                self.update_balance(game['user_id'], game['bet'])
                self.add_transaction({
                    'to_id': game['user_id'],
                    'amount': game['bet'],
                    'type': 'game_timeout',
                    'comment': 'Автовозврат (игра устарела)'
                })
                logger.info(f"⏰ Игра в тайную комнату пользователя {game['user_id']} удалена по таймауту")
                deleted_count += 1
            
            cursor.execute('DELETE FROM secret_room_games WHERE created_at < ? AND status = ?', (timeout_ago, 'active'))
            
            conn.commit()
            
            return deleted_count
        except Exception as e:
            logger.error(f"Ошибка при очистке старых игр: {e}")
            return 0
        finally:
            if conn:
                conn.close()

# СОЗДАЕМ ЭКЗЕМПЛЯР БД
db = SQLiteDatabase()

# Назначаем админов
for admin_id in ADMIN_IDS:
    user = db.get_user(admin_id)
    if user:
        if not user.get('is_admin'):
            conn = db.get_connection()
            cursor = conn.cursor()
            cursor.execute('UPDATE users SET is_admin = 1 WHERE user_id = ?', (admin_id,))
            conn.commit()
            conn.close()
            logger.info(f"👑 Админ {admin_id} активирован")
    else:
        conn = db.get_connection()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO users (user_id, is_admin) VALUES (?, 1)', (admin_id,))
        conn.commit()
        conn.close()
        logger.info(f"👑 Создан администратор {admin_id}")

# ====== КЛАВИАТУРЫ ======
def get_main_keyboard(user_id: int = None, chat_type: str = "private"):
    if chat_type != "private":
        return None
    
    # Только игры и переводы остаются в боте
    keyboard = [
        [KeyboardButton(text="🎮 Игры"), KeyboardButton(text="💸 Перевод")],
        [KeyboardButton(text="📱 Открыть Mini App")]  # Кнопка для открытия приложения
    ]

    if user_id and db.is_admin(user_id):
        keyboard.append([KeyboardButton(text="👑 Админ панель")])

    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

def get_admin_keyboard():
    keyboard = [
        [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="💰 Выдать баланс")],
        [KeyboardButton(text="🔄 Обнулить баланс"), KeyboardButton(text="🎫 Создать промокод")],
        [KeyboardButton(text="📋 Список промокодов"), KeyboardButton(text="📢 Рассылка")],
        [KeyboardButton(text="🔙 Выход")]
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)

def get_mines_game_keyboard(opened_cells: List[int] = None, game_over: bool = False, show_mines: List[int] = None):
    if opened_cells is None:
        opened_cells = []

    builder = InlineKeyboardBuilder()

    for i in range(25):
        if show_mines and i in show_mines:
            builder.button(text="💣", callback_data="ignore")
        elif i in opened_cells:
            builder.button(text="‎", callback_data="ignore")
        elif game_over:
            builder.button(text="‎", callback_data="ignore")
        else:
            builder.button(text="❓", callback_data=f"cell_{i}")

    builder.adjust(5)

    if not game_over:
        if len(opened_cells) == 0:
            builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_game"))
        else:
            builder.row(InlineKeyboardButton(text="💰 Забрать", callback_data="take_win"))

    return builder.as_markup()

def get_secret_room_keyboard(opened_doors: List[int] = None, game_over: bool = False, show_treasures: List[int] = None, show_monsters: List[int] = None):
    if opened_doors is None:
        opened_doors = []

    builder = InlineKeyboardBuilder()

    for i in range(1, 7):
        if game_over:
            if show_treasures and i in show_treasures:
                builder.button(text="💰", callback_data="ignore")
            elif show_monsters and i in show_monsters:
                builder.button(text="👹", callback_data="ignore")
            elif i in opened_doors:
                builder.button(text="📦", callback_data="ignore")
            else:
                builder.button(text="⬜", callback_data="ignore")
        elif i in opened_doors:
            builder.button(text="📦", callback_data="ignore")
        else:
            builder.button(text=f"🚪{i}", callback_data=f"secret_{i}")

    builder.adjust(3)

    if not game_over and len(opened_doors) == 0:
        builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_secret"))

    return builder.as_markup()

def get_box_keyboard(opened_boxes: List[int] = None, game_over: bool = False):
    if opened_boxes is None:
        opened_boxes = []

    builder = InlineKeyboardBuilder()

    for i in range(1, 4):
        if i in opened_boxes:
            builder.button(text="📦", callback_data="ignore")
        else:
            builder.button(text=f"🎁 Шкатулка {i}", callback_data=f"box_{i}")

    builder.adjust(3)

    if not game_over and len(opened_boxes) == 0:
        builder.row(InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_box"))

    return builder.as_markup()

def get_donate_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="📞 Связаться с поддержкой", url=f"https://t.me/{SUPPORT_USERNAME}")
    return builder.as_markup()

def get_bonus_keyboard(show_button: bool = True):
    if show_button:
        builder = InlineKeyboardBuilder()
        builder.button(text="🎁 Забрать бонус", callback_data="get_bonus")
        return builder.as_markup()
    return None

# ====== ЗАДАЧА ДЛЯ АВТОЗАВЕРШЕНИЯ СТАРЫХ ИГР ======
def cleanup_job():
    try:
        cleaned = db.cleanup_old_games()
        if cleaned > 0:
            logger.info(f"🧹 Автозавершение: удалено {cleaned} старых игр")
    except Exception as e:
        logger.error(f"Ошибка в задаче автозавершения: {e}")

# ====== ЗАДАЧА ДЛЯ ОЧИСТКИ СТАРЫХ ТРАНЗАКЦИЙ ======
def cleanup_transactions_job():
    try:
        cleaned = db.cleanup_old_transactions()
        if cleaned > 0:
            logger.info(f"🧹 Очистка транзакций: удалено {cleaned}")
    except Exception as e:
        logger.error(f"Ошибка при очистке транзакций: {e}")

# ====== ФОНОВАЯ ЗАДАЧА ДЛЯ ОЧИСТКИ БЛОКИРОВОК ======
async def cleanup_locks_task():
    while True:
        await asyncio.sleep(300)
        current_time = time.time()
        expired_locks = [uid for uid, last_time in lock_last_used.items() 
                        if current_time - last_time > LOCK_TIMEOUT]
        for uid in expired_locks:
            if uid in user_locks:
                del user_locks[uid]
            if uid in lock_last_used:
                del lock_last_used[uid]
        if expired_locks:
            logger.info(f"🧹 Очищено {len(expired_locks)} неактивных блокировок")

# ====== ОБРАБОТЧИКИ ======
@dp.message(CommandStart())
async def cmd_start(message: Message):
    user = message.from_user
    user_data = db.get_or_create_user(user.id, user.username, user.first_name, user.last_name)

    if message.chat.type == "private" and user_data.get('balance') == '0':
        success, msg = db.give_start_bonus(user.id)
        if success:
            balance = START_BONUS
            bonus_text = f"\n🎁 Стартовый бонус: {format_number(START_BONUS)} GRAM"
        else:
            balance = user_data.get('balance', '0')
            bonus_text = ""
    else:
        balance = user_data.get('balance', '0')
        bonus_text = ""

    bot_username = (await bot.me()).username
    invite_link = f"https://t.me/{bot_username}?startgroup=new"

    text = (
        f"🌟 Привет, {user.first_name}!\n\n"
        f"📱 Весь функционал теперь в Mini App:\n"
        f"• 👤 Профиль и баланс\n"
        f"• 🎁 Кейсы со скинами\n"
        f"• 📦 Инвентарь\n"
        f"• 🎫 Промокоды\n"
        f"• 📊 Топ и история\n\n"
        f"🎮 Игры доступны в чатах:\n"
        f"• 💣 Мины (4 мины, +20% за ход)\n"
        f"• 🚪 Тайная комната (3 сокровища)\n"
        f"• 📦 Шкатулки (x1.5)\n\n"
        f"💰 Твой баланс: {format_number(balance)} GRAM"
        f"{bonus_text}\n\n"
        f"👇 Нажми кнопку ниже, чтобы открыть приложение!"
    )

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 ОТКРЫТЬ MINI APP", web_app=WebAppInfo(url=MINI_APP_URL))],
        [InlineKeyboardButton(text="➕ Добавить бота в чат", url=invite_link)]
    ])

    await message.answer(text, reply_markup=keyboard)

@dp.message(Command("app"))
@dp.message(F.text == "📱 Открыть Mini App")
async def cmd_open_app(message: Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 ОТКРЫТЬ MINI APP", web_app=WebAppInfo(url=MINI_APP_URL))]
    ])
    
    await message.answer("📱 Нажми кнопку, чтобы открыть приложение:", reply_markup=keyboard)

@dp.message(Command("commands"))
async def show_commands(message: Message):
    if message.chat.type == "private":
        keyboard = get_main_keyboard(message.from_user.id, "private")
    else:
        keyboard = None
    
    text = (
        "📋 КОМАНДЫ:\n\n"
        "🎮 ИГРЫ В ЧАТЕ:\n"
        "• `мины [сумма]` или `мины фулл` - 💣 Мины\n"
        "• `тк [сумма]` или `тк фулл` - 🚪 Тайная комната\n"
        "• `шкатулки [сумма]` или `шкатулки фулл` - 📦 Шкатулки\n\n"
        "💸 ПЕРЕВОДЫ:\n"
        "• `п @username сумма` - перевести по юзернейму\n"
        "• `п сумма` (ответом) - перевести ответом\n\n"
        "📱 MINI APP:\n"
        "• `app` - открыть Mini App\n"
        "• Все остальные функции в приложении!"
    )

    await message.answer(text, parse_mode="Markdown", reply_markup=keyboard)

# ====== ОСТАВЛЯЕМ ТОЛЬКО ИГРЫ И ПЕРЕВОДЫ ======
# (весь остальной функционал перенесен в Mini App)

# ====== ИГРА МИНЫ ======
@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.lower().startswith("мины"))
async def mines_start(message: Message):
    if message.sender_chat:
        await message.answer("❌ Каналы не могут играть в игры. Напишите от лица аккаунта.")
        return
    
    db.cleanup_old_games()
    
    user = message.from_user
    text = message.text.lower()

    db.get_or_create_user(user.id, user.username, user.first_name, user.last_name)

    has_game, game_name = db.has_active_game(user.id)
    if has_game:
        await message.answer(f"❌ У вас уже есть активная игра в {game_name}!\nСначала завершите текущую игру.")
        return

    parts = text.split()
    if len(parts) < 2:
        await message.answer("❌ Использование: мины [сумма] или мины фулл\nНапример: мины 100 или мины фулл")
        return

    if parts[1] == "фулл":
        bet = db.get_balance(user.id)
    else:
        bet = parts[1]
    
    balance = db.get_balance(user.id)
    is_valid, error_msg = validate_bet(bet, balance)
    if not is_valid:
        await message.answer(error_msg)
        return

    success, msg, new_balance = db.update_balance(user.id, '-' + bet)
    if not success:
        await message.answer(msg)
        return

    all_cells = list(range(25))
    mines_positions = random.sample(all_cells, MINES_COUNT)

    success = db.start_mines_game(user.id, message.chat.id, bet, mines_positions)
    
    if not success:
        db.update_balance(user.id, bet)
        await message.answer("❌ Ошибка создания игры. Попробуйте еще раз.")
        return

    user_link = f"<a href='tg://user?id={user.id}'>{user.first_name}</a>"

    await message.answer(
        f"{user_link}, вы начали игру минное поле!\n"
        f"💰 Ставка: {format_number(bet)} GRAM\n"
        f"💵 Выигрыш: x1,0 | {format_number(bet)} GRAM",
        parse_mode="HTML",
        reply_markup=get_mines_game_keyboard()
    )

@dp.callback_query(F.data.startswith("cell_"))
async def process_mines_cell(callback: CallbackQuery):
    user_id = callback.from_user.id
    
    lock = await get_user_lock(user_id)
    
    async with lock:
        cell = int(callback.data.split("_")[1])

        game = db.get_mines_game(user_id)
        if not game:
            await callback.answer("❌ Игра не найдена", show_alert=True)
            return

        result = db.open_cell(user_id, cell)

        if result['status'] == 'error':
            await callback.answer(result['message'], show_alert=True)
            return

        user = callback.from_user
        user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"
        
        if result['status'] == 'lost':
            await callback.message.edit_text(
                f"{user_link}, игра завершена!\n\n"
                f"💵 Вы проиграли",
                parse_mode="HTML",
                reply_markup=get_mines_game_keyboard(
                    opened_cells=result['opened_cells'],
                    game_over=True,
                    show_mines=result['mines_positions']
                )
            )
            await callback.answer(f"💥", show_alert=False)

        elif result['status'] == 'win':
            new_balance = result.get('new_balance', db.get_balance(user_id))
            await callback.message.edit_text(
                f"{user_link}, игра завершена!\n\n"
                f"🎉 Вы выиграли\n"
                f"💰 Сумма: {format_number(result['amount'])} GRAM\n"
                f"💵 Новый баланс: {format_number(new_balance)} GRAM",
                parse_mode="HTML",
                reply_markup=get_mines_game_keyboard(
                    opened_cells=result['opened_cells'],
                    game_over=True,
                    show_mines=result['mines_positions']
                )
            )
            await callback.answer(f"💰", show_alert=False)

        elif result['status'] == 'continue':
            bet_dec = Decimal(str(result['bet']).replace(' ', ''))
            win_dec = Decimal(str(result['current_win']).replace(' ', ''))
            multiplier = win_dec / bet_dec
            
            await callback.message.edit_text(
                f"{user_link}, вы начали игру минное поле!\n"
                f"💰 Ставка: {format_number(result['bet'])} GRAM\n"
                f"💵 Выигрыш: x{multiplier:.2f} | {format_number(result['current_win'])} GRAM",
                parse_mode="HTML",
                reply_markup=get_mines_game_keyboard(result['opened_cells'])
            )
            await callback.answer(f"✅", show_alert=False)

@dp.callback_query(F.data == "take_win")
async def take_mines_win(callback: CallbackQuery):
    user_id = callback.from_user.id
    result = db.take_win(user_id)

    if result['status'] == 'error':
        await callback.answer(result['message'], show_alert=True)
        return

    user = callback.from_user
    user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"

    new_balance = result.get('new_balance', db.get_balance(user_id))
    
    await callback.message.edit_text(
        f"{user_link}, вы забрали выигрыш!\n"
        f"💰 Сумма: {format_number(result['amount'])} GRAM",
        parse_mode="HTML",
        reply_markup=get_mines_game_keyboard(
            opened_cells=result['opened_cells'],
            game_over=True,
            show_mines=result['mines_positions']
        )
    )
    await callback.answer(f"💰", show_alert=False)

@dp.callback_query(F.data == "cancel_game")
async def cancel_mines_game(callback: CallbackQuery):
    user_id = callback.from_user.id
    game = db.get_mines_game(user_id)

    if not game:
        await callback.answer("❌ Игра не найдена", show_alert=True)
        return

    success, msg, new_balance = db.update_balance(user_id, game['bet'])
    if success:
        db.add_transaction({
            'to_id': user_id,
            'amount': game['bet'],
            'type': 'mines_cancel',
            'chat_id': game['chat_id'],
            'created_at': datetime.now().isoformat()
        })
    db.end_mines_game(user_id)

    user = callback.from_user
    user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"

    await callback.message.edit_text(f"{user_link} ❌ ОТМЕНА ИГРЫ ❌", parse_mode="HTML")
    await asyncio.sleep(0.5)
    await callback.message.edit_text(
        f"{user_link} отменил игру\n"
        f"💰 Ставка {format_number(game['bet'])} GRAM возвращена",
        parse_mode="HTML"
    )
    await callback.answer("✅ Игра отменена, ставка возвращена", show_alert=False)

# ====== ИГРА ШКАТУЛКИ ======
@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.lower().startswith("шкатулки"))
async def box_start(message: Message):
    if message.sender_chat:
        await message.answer("❌ Каналы не могут играть в игры. Напишите от лица аккаунта.")
        return
    
    db.cleanup_old_games()
    
    user = message.from_user
    text = message.text.lower()

    db.get_or_create_user(user.id, user.username, user.first_name, user.last_name)

    has_game, game_name = db.has_active_game(user.id)
    if has_game:
        await message.answer(f"❌ У вас уже есть активная игра в {game_name}!\nСначала завершите текущую игру.")
        return

    parts = text.split()
    if len(parts) < 2:
        await message.answer("❌ Использование: шкатулки [сумма] или шкатулки фулл\nНапример: шкатулки 100")
        return

    if parts[1] == "фулл":
        bet = db.get_balance(user.id)
    else:
        bet = parts[1]
    
    balance = db.get_balance(user.id)
    is_valid, error_msg = validate_bet(bet, balance)
    if not is_valid:
        await message.answer(error_msg)
        return

    success, msg, new_balance = db.update_balance(user.id, '-' + bet)
    if not success:
        await message.answer(msg)
        return

    success = db.start_box_game(user.id, message.chat.id, bet)
    
    if not success:
        db.update_balance(user.id, bet)
        await message.answer("❌ Ошибка создания игры. Попробуйте еще раз.")
        return

    anim_msg = await message.answer("📦 Перемешиваем шкатулки...")
    await asyncio.sleep(0.5)
    await anim_msg.edit_text("🎁 В одной из них золото!")
    await asyncio.sleep(0.5)
    await anim_msg.delete()

    user_link = f"<a href='tg://user?id={user.id}'>{user.first_name}</a>"

    await message.answer(
        f"{user_link} начал игру в шкатулки!\n"
        f"💰 Ставка: {format_number(bet)} GRAM\n"
        f"💎 Выигрыш: {format_number(str(int(Decimal(bet) * Decimal('1.5'))))} GRAM (x1.5)\n\n"
        f"Выберите шкатулку:",
        parse_mode="HTML",
        reply_markup=get_box_keyboard()
    )

@dp.callback_query(F.data.startswith("box_"))
async def process_box(callback: CallbackQuery):
    user_id = callback.from_user.id
    
    lock = await get_user_lock(user_id)
    
    async with lock:
        box_num = int(callback.data.split("_")[1])

        game = db.get_box_game(user_id)
        if not game:
            await callback.answer("❌ Игра не найдена", show_alert=True)
            return

        result = db.open_box(user_id, box_num)

        if result['status'] == 'error':
            await callback.answer(result['message'], show_alert=True)
            return

        user = callback.from_user
        user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"
        
        if result['status'] == 'win':
            new_balance = result.get('new_balance', db.get_balance(user_id))
            await callback.message.edit_text(
                f"{user_link} 🎉 Нашел Золото! 🎉\n"
                f"💰 Выигрыш: {format_number(result['amount'])} GRAM\n"
                f"💵 Новый баланс: {format_number(new_balance)} GRAM",
                parse_mode="HTML"
            )
            await callback.answer(f"💰 Вы выиграли {format_number(result['amount'])} GRAM!", show_alert=False)

        elif result['status'] == 'lost':
            await callback.message.edit_text(
                f"{user_link} 😢 Все шкатулки пусты...\n"
                f"💰 Потеряно: {format_number(result['bet'])} GRAM",
                parse_mode="HTML"
            )
            await callback.answer(f"😢 Вы проиграли {format_number(result['bet'])} GRAM", show_alert=False)

        elif result['status'] == 'continue':
            remaining = result['remaining']
            text = f"{user_link} открыл шкатулку {box_num}... там пусто 😢\n\n"
            text += f"Осталось шкатулок: {remaining}\n"
            text += f"💰 Ставка: {format_number(game['bet'])} GRAM\n"
            text += f"💎 Выигрыш: {format_number(str(int(Decimal(game['bet']) * Decimal('1.5'))))} GRAM"
            
            await callback.message.edit_text(
                text,
                parse_mode="HTML",
                reply_markup=get_box_keyboard(result['opened'])
            )
            await callback.answer(f"Шкатулка {box_num} пуста", show_alert=False)

@dp.callback_query(F.data == "cancel_box")
async def cancel_box_game(callback: CallbackQuery):
    user_id = callback.from_user.id
    game = db.get_box_game(user_id)

    if not game:
        await callback.answer("❌ Игра не найдена", show_alert=True)
        return

    success, msg, new_balance = db.update_balance(user_id, game['bet'])
    if success:
        db.add_transaction({
            'to_id': user_id,
            'amount': game['bet'],
            'type': 'box_cancel',
            'chat_id': game['chat_id'],
            'created_at': datetime.now().isoformat()
        })
    db.end_box_game(user_id)

    user = callback.from_user
    user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"

    new_balance = new_balance if 'new_balance' in locals() else db.get_balance(user_id)
    await callback.message.edit_text(
        f"{user_link} отменил игру\n"
        f"💰 Ставка {format_number(game['bet'])} GRAM возвращена\n"
        f"💵 Новый баланс: {format_number(new_balance)} GRAM",
        parse_mode="HTML"
    )
    await callback.answer("✅ Игра отменена, ставка возвращена", show_alert=False)

# ====== ИГРА ТАЙНАЯ КОМНАТА ======
@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.lower().startswith("тк"))
async def secret_room_start(message: Message):
    if message.sender_chat:
        await message.answer("❌ Каналы не могут играть в игры. Напишите от лица аккаунта.")
        return
    
    db.cleanup_old_games()
    
    user = message.from_user
    text = message.text.lower()

    db.get_or_create_user(user.id, user.username, user.first_name, user.last_name)

    has_game, game_name = db.has_active_game(user.id)
    if has_game:
        await message.answer(f"❌ У вас уже есть активная игра в {game_name}!\nСначала завершите текущую игру.")
        return

    parts = text.split()
    if len(parts) < 2:
        await message.answer("❌ Использование: тк [сумма] или тк фулл\nНапример: тк 1000 или тк фулл")
        return

    if parts[1] == "фулл":
        bet = db.get_balance(user.id)
    else:
        bet = parts[1]
    
    balance = db.get_balance(user.id)
    is_valid, error_msg = validate_bet(bet, balance)
    if not is_valid:
        await message.answer(error_msg)
        return

    if Decimal(bet) < 100:
        await message.answer("❌ Минимальная ставка для тайной комнаты: 100 GRAM")
        return

    success, msg, new_balance = db.update_balance(user.id, '-' + bet)
    if not success:
        await message.answer(msg)
        return

    success = db.start_secret_room(user.id, message.chat.id, bet)
    
    if not success:
        db.update_balance(user.id, bet)
        await message.answer("❌ Ошибка создания игры. Попробуйте еще раз.")
        return

    anim_msg = await message.answer("🔮 Открываем портал в Тайную комнату...")
    await asyncio.sleep(0.5)
    await anim_msg.edit_text("🔮 За дверями скрываются сокровища...")
    await asyncio.sleep(0.5)
    await anim_msg.edit_text("🔮 И монстры... 🫣")
    await asyncio.sleep(0.5)
    await anim_msg.delete()

    user_link = f"<a href='tg://user?id={user.id}'>{user.first_name}</a>"

    await message.answer(
        f"{user_link} вошел в Тайную комнату!\n\n"
        f"🔮 Правила:\n"
        f"• Перед вами 6 дверей\n"
        f"• За 3 дверьми спрятаны сокровища (+50% к выигрышу)\n"
        f"• За 2 дверьми прячутся монстры (проигрыш)\n"
        f"• 1 дверь пустая\n\n"
        f"💰 Ставка: {format_number(bet)} GRAM\n"
        f"💵 Текущий выигрыш: {format_number(bet)} GRAM\n"
        f"🎯 Осталось найти: 3 сокровища",
        parse_mode="HTML",
        reply_markup=get_secret_room_keyboard()
    )

@dp.callback_query(F.data.startswith("secret_"))
async def process_secret_door(callback: CallbackQuery):
    user_id = callback.from_user.id
    
    lock = await get_user_lock(user_id)
    
    async with lock:
        door = int(callback.data.split("_")[1])

        game = db.get_secret_room(user_id)
        if not game:
            await callback.answer("❌ Игра не найдена", show_alert=True)
            return

        result = db.open_secret_door(user_id, door)

        if result['status'] == 'error':
            await callback.answer(result['message'], show_alert=True)
            return

        user = callback.from_user
        user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"
        
        if result['status'] == 'lost':
            await callback.message.edit_text(
                f"{user_link} проиграл! 💔\n\n"
                f"👹 За дверью {door} был монстр!\n"
                f"🚪 Открыто дверей: {result['doors_count']}/6\n"
                f"💰 Потеряно: {format_number(result['bet'])} GRAM",
                parse_mode="HTML",
                reply_markup=get_secret_room_keyboard(
                    opened_doors=result['opened_doors'],
                    game_over=True,
                    show_treasures=result['treasure_doors'],
                    show_monsters=result['monster_doors']
                )
            )
            await callback.answer(f"👹 Вас съел монстр!", show_alert=False)

        elif result['status'] == 'win':
            new_balance = result.get('new_balance', db.get_balance(user_id))
            await callback.message.edit_text(
                f"{user_link} нашел все сокровища! 🎉\n\n"
                f"💰 Найдено сокровищ: 3/3\n"
                f"🚪 Открыто дверей: {result['doors_count']}/6\n"
                f"💎 Выигрыш: {format_number(result['amount'])} GRAM\n"
                f"💵 Новый баланс: {format_number(new_balance)} GRAM",
                parse_mode="HTML",
                reply_markup=get_secret_room_keyboard(
                    opened_doors=result['opened_doors'],
                    game_over=True,
                    show_treasures=result['treasure_doors'],
                    show_monsters=result['monster_doors']
                )
            )
            await callback.answer(f"💰 Вы выиграли {format_number(result['amount'])} GRAM!", show_alert=False)

        elif result['status'] == 'treasure':
            await callback.message.edit_text(
                f"{user_link} в Тайной комнате!\n\n"
                f"✅ За дверью {door} нашлось сокровище! +50% к выигрышу\n"
                f"💰 Текущий выигрыш: {format_number(result['current_win'])} GRAM\n"
                f"🎯 Осталось найти: {result['remaining']}/3 сокровищ\n"
                f"🚪 Открыто дверей: {result['doors_count']}/6",
                parse_mode="HTML",
                reply_markup=get_secret_room_keyboard(result['opened_doors'])
            )
            await callback.answer(f"💰 Найдено сокровище!", show_alert=False)

        elif result['status'] == 'empty':
            await callback.message.edit_text(
                f"{user_link} в Тайной комнате!\n\n"
                f"🚪 За дверью {door} ничего не оказалось...\n"
                f"💰 Текущий выигрыш: {format_number(result['current_win'])} GRAM\n"
                f"🎯 Осталось найти: {result['remaining']}/3 сокровищ\n"
                f"🚪 Открыто дверей: {result['doors_count']}/6",
                parse_mode="HTML",
                reply_markup=get_secret_room_keyboard(result['opened_doors'])
            )
            await callback.answer(f"🚪 Дверь {door} пуста", show_alert=False)

@dp.callback_query(F.data == "cancel_secret")
async def cancel_secret_room(callback: CallbackQuery):
    user_id = callback.from_user.id
    result = db.cancel_secret_room(user_id)

    if result['status'] == 'error':
        await callback.answer(result['message'], show_alert=True)
        return

    user = callback.from_user
    user_link = f"<a href='tg://user?id={user_id}'>{user.first_name}</a>"

    new_balance = result.get('new_balance', db.get_balance(user_id))
    await callback.message.edit_text(
        f"{user_link} покинул Тайную комнату\n"
        f"💰 Ставка {format_number(result['amount'])} GRAM возвращена\n"
        f"💵 Новый баланс: {format_number(new_balance)} GRAM",
        parse_mode="HTML"
    )
    await callback.answer("✅ Игра отменена, ставка возвращена", show_alert=False)

# ====== ПЕРЕВОДЫ ======
@dp.message(F.chat.type.in_({"group", "supergroup"}), F.reply_to_message, F.text.lower().startswith("п "))
async def chat_transfer_reply(message: Message):
    if not message.reply_to_message:
        return

    to_user = message.reply_to_message.from_user
    if to_user.is_bot:
        await message.answer("❌ Нельзя переводить боту")
        return

    from_user = message.from_user
    text = message.text

    db.get_or_create_user(from_user.id, from_user.username, from_user.first_name, from_user.last_name)
    db.get_or_create_user(to_user.id, to_user.username, to_user.first_name, to_user.last_name)

    parts = text.split()
    if len(parts) < 2:
        await message.answer("❌ Использование: п сумма (ответом на сообщение)")
        return

    try:
        amount = parts[1]
        Decimal(amount)
    except:
        await message.answer("❌ Укажите корректную сумму")
        return

    if Decimal(amount) <= 0:
        await message.answer("❌ Сумма должна быть положительной")
        return

    if to_user.id == from_user.id:
        await message.answer("❌ Нельзя перевести самому себе")
        return

    success, msg = db.transfer(from_user.id, to_user.id, amount, message.chat.id)
    if success:
        from_link = f"<a href='tg://user?id={from_user.id}'>{from_user.first_name}</a>"
        to_link = f"<a href='tg://user?id={to_user.id}'>{to_user.first_name}</a>"
        response = f"{from_link} перевел {format_number(amount)} GRAM для {to_link}"
        await message.answer(response, parse_mode="HTML")
    else:
        await message.answer(msg)

@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.lower().startswith("п @"))
async def chat_transfer_username(message: Message):
    text = message.text
    from_user = message.from_user
    db.get_or_create_user(from_user.id, from_user.username, from_user.first_name, from_user.last_name)

    parts = text.split()
    if len(parts) < 3:
        await message.answer("❌ Использование: п @username сумма")
        return

    username = parts[1]
    try:
        amount = parts[2]
        Decimal(amount)
    except:
        await message.answer("❌ Укажите корректную сумму")
        return

    if Decimal(amount) <= 0:
        await message.answer("❌ Сумма должна быть положительной")
        return

    to_user_data = db.get_user_by_username(username)
    if not to_user_data:
        await message.answer("❌ Пользователь не найден")
        return

    to_id = to_user_data['user_id']

    if to_id == from_user.id:
        await message.answer("❌ Нельзя перевести самому себе")
        return

    success, msg = db.transfer(from_user.id, to_id, amount, message.chat.id)
    if success:
        from_link = f"<a href='tg://user?id={from_user.id}'>{from_user.first_name}</a>"
        to_link = f"<a href='tg://user?id={to_id}'>{to_user_data['first_name']}</a>"
        response = f"{from_link} перевел {format_number(amount)} GRAM для {to_link}"
        await message.answer(response, parse_mode="HTML")
    else:
        await message.answer(msg)

# ====== АДМИНКА (остается в боте для админов) ======
@dp.message(F.text == "👑 Админ панель")
async def cmd_admin(message: Message):
    if not db.is_admin(message.from_user.id):
        await message.answer("❌ У вас нет прав администратора")
        return
    await message.answer("👑 Админ-панель", reply_markup=get_admin_keyboard())

@dp.message(F.text == "📊 Статистика")
async def admin_stats(message: Message):
    if not db.is_admin(message.from_user.id):
        return
    stats = db.get_stats()
    promocodes = db.get_all_promocodes()
    active_promocodes = sum(1 for p in promocodes if p.get('active', False))
    total_uses = sum(p.get('uses', 0) for p in promocodes)

    text = (
        "📊 Статистика:\n\n"
        f"👥 Всего: {stats['total_users']}\n"
        f"📈 Новых сегодня: {stats['today_users']}\n"
        f"💰 Общий баланс: {format_number(stats['total_balance'])} GRAM\n\n"
        f"🎫 Промокоды:\n"
        f"• Всего: {len(promocodes)}\n"
        f"• Активных: {active_promocodes}\n"
        f"• Использований: {total_uses}"
    )
    await message.answer(text, parse_mode="Markdown")

@dp.message(F.text == "💰 Выдать баланс")
async def admin_give_balance(message: Message, state: FSMContext):
    if not db.is_admin(message.from_user.id):
        return
    await message.answer("Введите ID пользователя:")
    await state.set_state(AdminStates.waiting_for_user_id)

@dp.message(AdminStates.waiting_for_user_id)
async def admin_process_user_id(message: Message, state: FSMContext):
    try:
        target_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Некорректный ID. Введите число")
        await state.clear()
        return

    user = db.get_user(target_id)
    if user:
        name = user.get('first_name') or f"ID {target_id}"
        await message.answer(f"✅ Пользователь найден: {name}\nВведите сумму (можно с пробелами, K, M, B):")
    else:
        await message.answer(f"⚠️ Пользователь с ID {target_id} не найден. Введите сумму для создания:")

    await state.update_data(target_id=target_id)
    await state.set_state(AdminStates.waiting_for_amount)

@dp.message(AdminStates.waiting_for_amount)
async def admin_process_amount(message: Message, state: FSMContext):
    amount = parse_amount(message.text)

    if amount is None:
        await message.answer("❌ Некорректная сумма. Введите число (можно с пробелами, K, M, B)")
        return

    try:
        if Decimal(amount) == 0:
            await message.answer("❌ Сумма не может быть нулевой")
            return
    except:
        pass

    data = await state.get_data()
    target_id = data['target_id']

    success, msg, new_balance = db.update_balance(target_id, amount)
    if success:
        user = db.get_user(target_id)
        name = user.get('first_name') or f"ID {target_id}" if user else f"ID {target_id}"

        action = "начислено" if not amount.startswith('-') else "списано"
        abs_amount = amount[1:] if amount.startswith('-') else amount

        await message.answer(
            f"✅ Пользователю {name}\n"
            f"{action}: {format_number(abs_amount)} GRAM\n"
            f"💰 Новый баланс: {format_number(new_balance)} GRAM",
            parse_mode="Markdown"
        )
    else:
        await message.answer(msg)
    
    await state.clear()

@dp.message(F.text == "🔄 Обнулить баланс")
async def admin_reset_balance(message: Message, state: FSMContext):
    if not db.is_admin(message.from_user.id):
        return
    await message.answer("Введите ID пользователя:")
    await state.set_state(AdminStates.waiting_for_reset_user_id)

@dp.message(AdminStates.waiting_for_reset_user_id)
async def admin_process_reset_user(message: Message, state: FSMContext):
    try:
        target_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ Некорректный ID. Введите число")
        await state.clear()
        return

    user = db.get_user(target_id)
    if not user:
        builder = InlineKeyboardBuilder()
        builder.button(text="✅ Да, создать", callback_data=f"confirm_reset_new_{target_id}")
        builder.button(text="❌ Отмена", callback_data="cancel_reset")
        await message.answer(
            f"⚠️ Пользователь с ID {target_id} не найден. Создать?",
            reply_markup=builder.as_markup()
        )
        await state.clear()
        return

    name = user.get('first_name') or 'Нет имени'
    balance = user['balance']

    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, обнулить", callback_data=f"confirm_reset_{target_id}")
    builder.button(text="❌ Отмена", callback_data="cancel_reset")

    await message.answer(
        f"👤 Пользователь: {name}\n"
        f"🆔 {target_id}\n"
        f"💰 Баланс: {format_number(balance)} GRAM\n\n"
        f"❓ Обнулить?",
        parse_mode="Markdown",
        reply_markup=builder.as_markup()
    )
    await state.clear()

@dp.callback_query(F.data.startswith("confirm_reset_"))
async def confirm_reset_balance(callback: CallbackQuery):
    target_id = int(callback.data.replace("confirm_reset_", ""))
    admin_id = callback.from_user.id

    if not db.is_admin(admin_id):
        await callback.answer("❌ Нет прав", show_alert=True)
        return

    user = db.get_user(target_id)
    if not user:
        await callback.message.edit_text("❌ Пользователь не найден")
        await callback.answer()
        return

    old_balance = user['balance']
    name = user.get('first_name') or f"ID {target_id}"

    success, msg, _ = db.reset_balance(target_id)
    if success:
        await callback.message.edit_text(
            f"✅ Баланс обнулен!\n\n"
            f"👤 {name}\n"
            f"🆔 {target_id}\n"
            f"💰 Было: {format_number(old_balance)} GRAM\n"
            f"💵 Стало: 0 GRAM",
            parse_mode="Markdown"
        )
    else:
        await callback.message.edit_text(msg)

    try:
        await bot.send_message(
            target_id,
            f"⚠️ Ваш баланс обнулен администратором.\n"
            f"💰 Предыдущий баланс: {format_number(old_balance)} GRAM"
        )
    except:
        pass

    await callback.answer("✅ Баланс обнулен")

@dp.callback_query(F.data.startswith("confirm_reset_new_"))
async def confirm_reset_new_user(callback: CallbackQuery):
    target_id = int(callback.data.replace("confirm_reset_new_", ""))
    admin_id = callback.from_user.id

    if not db.is_admin(admin_id):
        await callback.answer("❌ Нет прав", show_alert=True)
        return

    db.get_or_create_user(target_id)
    db.reset_balance(target_id)

    await callback.message.edit_text(
        f"✅ Пользователь создан и обнулен!\n\n"
        f"🆔 {target_id}\n"
        f"💰 Баланс: 0 GRAM",
        parse_mode="Markdown"
    )
    await callback.answer()

@dp.callback_query(F.data == "cancel_reset")
async def cancel_reset(callback: CallbackQuery):
    await callback.message.edit_text("❌ Операция отменена")
    await callback.answer()

@dp.message(F.text == "🎫 Создать промокод")
async def admin_create_promocode(message: Message, state: FSMContext):
    if not db.is_admin(message.from_user.id):
        return

    await message.answer(
        "🎫 Создание промокода\n\n"
        "Введите код (например: SUMMER2024):",
        parse_mode="Markdown"
    )
    await state.set_state(AdminStates.waiting_for_promo_code)

@dp.message(AdminStates.waiting_for_promo_code)
async def admin_process_promo_code(message: Message, state: FSMContext):
    code = message.text.strip().upper()

    await state.update_data(promo_code=code)
    await message.answer("Введите сумму GRAM (можно с пробелами, K, M, B):")
    await state.set_state(AdminStates.waiting_for_promo_amount)

@dp.message(AdminStates.waiting_for_promo_amount)
async def admin_process_promo_amount(message: Message, state: FSMContext):
    amount = parse_amount(message.text)

    if amount is None or amount == '0':
        await message.answer("❌ Некорректная сумма. Введите положительное число")
        return

    await state.update_data(promo_amount=amount)
    await message.answer("Введите количество использований (0 = безлимит):")
    await state.set_state(AdminStates.waiting_for_promo_uses)

@dp.message(AdminStates.waiting_for_promo_uses)
async def admin_process_promo_uses(message: Message, state: FSMContext):
    try:
        uses = int(message.text.strip())
        if uses < 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Некорректное число. Введите 0 или положительное число")
        return

    data = await state.get_data()
    code = data['promo_code']
    amount = data['promo_amount']

    success, msg, promocode = db.create_promocode(code, amount, uses)
    if success:
        await message.answer(
            f"✅ Промокод создан!\n\n"
            f"📋 Код: `{code}`\n"
            f"💰 Сумма: {format_number(amount)} GRAM\n"
            f"📊 Использований: {'Безлимит' if uses == 0 else uses}",
            parse_mode="Markdown"
        )
    else:
        await message.answer(msg)
    
    await state.clear()

@dp.message(F.text == "📋 Список промокодов")
async def admin_list_promocodes(message: Message):
    if not db.is_admin(message.from_user.id):
        return

    promocodes = db.get_all_promocodes()

    if not promocodes:
        await message.answer("📭 Промокоды не созданы")
        return

    text = "📋 Промокоды:\n\n"

    for p in promocodes:
        status = "✅" if p.get('active') else "❌"
        uses = f"{p['uses']}/{p['max_uses']}" if p['max_uses'] > 0 else f"{p['uses']}/∞"
        text += f"{status} `{p['code']}` - {format_number(p['amount'])} GRAM ({uses})\n"

    if len(text) > 4000:
        parts = [text[i:i+4000] for i in range(0, len(text), 4000)]
        for part in parts:
            await message.answer(part, parse_mode="Markdown")
    else:
        await message.answer(text, parse_mode="Markdown")

@dp.message(F.text == "📢 Рассылка")
async def admin_broadcast(message: Message, state: FSMContext):
    if not db.is_admin(message.from_user.id):
        return

    await message.answer(
        "📢 Рассылка\n\n"
        "Введите текст для рассылки.\n"
        "Можно использовать HTML теги (b, i, code, a)",
        parse_mode="Markdown"
    )
    await state.set_state(AdminStates.waiting_for_broadcast)

@dp.message(AdminStates.waiting_for_broadcast)
async def admin_process_broadcast(message: Message, state: FSMContext):
    text = message.text
    
    status_msg = await message.answer("📨 Подготовка рассылки...")
    
    users = db.get_all_users()
    total = len(users)
    
    await status_msg.edit_text(f"📨 Начинаю рассылку {total} пользователям...\n⏳ Это может занять несколько минут")
    
    sent = 0
    failed = 0
    blocked = 0
    
    for i, user in enumerate(users):
        try:
            await bot.send_message(user['user_id'], text, parse_mode="HTML")
            sent += 1
            
            if i % 10 == 0:
                await status_msg.edit_text(
                    f"📨 Рассылка...\n"
                    f"✅ Отправлено: {sent}\n"
                    f"❌ Ошибок: {failed}\n"
                    f"🚫 Заблокировали: {blocked}\n"
                    f"📊 Прогресс: {i}/{total}"
                )
            
            await asyncio.sleep(0.1)
            
        except Exception as e:
            error_str = str(e)
            if "blocked" in error_str or "deactivated" in error_str:
                blocked += 1
            else:
                failed += 1
            logger.error(f"Ошибка отправки пользователю {user['user_id']}: {e}")
    
    await status_msg.edit_text(
        f"✅ Рассылка завершена!\n\n"
        f"📊 Статистика:\n"
        f"• Всего пользователей: {total}\n"
        f"• ✅ Доставлено: {sent}\n"
        f"• 🚫 Заблокировали бота: {blocked}\n"
        f"• ❌ Ошибок: {failed}",
        parse_mode="Markdown"
    )
    
    await state.clear()

@dp.message(F.text == "🔙 Выход")
async def admin_exit(message: Message):
    keyboard = get_main_keyboard(message.from_user.id, message.chat.type)
    await message.answer("Главное меню:", reply_markup=keyboard)

@dp.callback_query(F.data == "ignore")
async def ignore_callback(callback: CallbackQuery):
    await callback.answer()

# ====== НОВЫЕ ОБРАБОТЧИКИ ДЛЯ MINI APP ======
@dp.message(F.web_app_data)
async def handle_web_app_data(message: Message):
    """Обрабатывает данные из Mini App"""
    try:
        data = json.loads(message.web_app_data.data)
        user_id = message.from_user.id
        
        logger.info(f"📱 Mini App запрос от {user_id}: {data}")
        
        action = data.get('action')
        
        # Проверка админа
        if action == 'check_admin':
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'admin_status',
                    'isAdmin': db.is_admin(user_id)
                })
            )
            return
        
        # Получение профиля
        if action == 'get_profile':
            user = db.get_user(user_id)
            if user:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'profile',
                        'id': user_id,
                        'name': user.get('first_name', ''),
                        'username': f"@{user.get('username')}" if user.get('username') else '-',
                        'date': user.get('created_at', '')[:10]
                    })
                )
            return
        
        # Получение баланса
        if action == 'get_balance':
            balance = db.get_balance(user_id)
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'balance',
                    'balance': balance
                })
            )
            return
        
        # Получение инвентаря
        if action == 'get_inventory':
            skins = db.get_user_skins(user_id)
            total_value = Decimal('0')
            for s in skins:
                total_value += Decimal(s['price'])
            
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'inventory',
                    'skins': skins,
                    'count': len(skins),
                    'total_value': str(total_value)
                }, default=str)
            )
            return
        
        # Получение топа
        if action == 'get_top':
            top_users = db.get_top_users(10)
            users_list = []
            for i, u in enumerate(top_users, 1):
                name = u.get('first_name') or u.get('username') or f"User{u['user_id']}"
                if len(name) > 15:
                    name = name[:12] + "..."
                users_list.append({
                    'rank': i,
                    'name': name,
                    'balance': u['balance']
                })
            
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'top',
                    'users': users_list
                }, default=str)
            )
            return
        
        # Получение истории
        if action == 'get_history':
            history = db.get_history(user_id, 20)
            history_list = []
            
            for tx in history:
                is_in = tx.get('to_id') == user_id
                amount = tx['amount']
                tx_type = tx.get('type', 'transfer')
                
                # Описание типа транзакции
                descriptions = {
                    'transfer': 'Перевод',
                    'daily_bonus': 'Ежедневный бонус',
                    'start_bonus': 'Стартовый бонус',
                    'mines_win': 'Выигрыш в мины',
                    'mines_cancel': 'Отмена игры (мины)',
                    'secret_room_win': 'Выигрыш в тайной комнате',
                    'secret_room_cancel': 'Отмена игры (тайная комната)',
                    'box_win': 'Выигрыш в шкатулки',
                    'box_cancel': 'Отмена игры (шкатулки)',
                    'skin_sale': 'Продажа скина',
                    'promocode': 'Активация промокода',
                    'game_timeout': 'Автовозврат ставки',
                    'balance_reset': 'Обнуление баланса'
                }
                
                description = descriptions.get(tx_type, tx_type)
                
                history_list.append({
                    'type': 'in' if is_in else 'out',
                    'amount': amount,
                    'description': description,
                    'date': tx.get('created_at', '')[:16].replace('T', ' ')
                })
            
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'history',
                    'history': history_list
                }, default=str)
            )
            return
        
        # Проверка бонус кейса
        if action == 'check_bonus':
            can_get, next_bonus = db.can_get_bonus_case(user_id)
            if not can_get and next_bonus:
                time_left = next_bonus - datetime.now()
                minutes = int(time_left.total_seconds() // 60)
                seconds = int(time_left.total_seconds() % 60)
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'bonus_status',
                        'available': False,
                        'minutes': minutes,
                        'seconds': seconds
                    })
                )
            else:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'bonus_status',
                        'available': True
                    })
                )
            return
        
        # Открытие бонус кейса
        if action == 'open_bonus_case':
            can_get, next_bonus = db.can_get_bonus_case(user_id)
            if not can_get:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'case_result',
                        'html': '❌ Бонусный кейс ещё не доступен'
                    })
                )
                return
            
            result = db.open_bonus_case(user_id)
            if result['status'] == 'success':
                skin = result['skin']
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 72px; margin-bottom: 20px; animation: scaleIn 0.5s;">🎁</div>
                        <div style="font-size: 28px; font-weight: 800; margin-bottom: 15px; background: linear-gradient(135deg, #f6d365, #fda085); -webkit-background-clip: text; -webkit-text-fill-color: transparent;">{skin['name']}</div>
                        <div style="font-size: 20px; margin-bottom: 15px; color: rgba(255,255,255,0.7);">{skin['rarity']}</div>
                        <div style="font-size: 36px; font-weight: 800; color: #f6d365;">{format_number(skin['price'])} GRAM</div>
                    </div>
                """
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'case_result',
                        'html': html
                    })
                )
            else:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'case_result',
                        'html': f'❌ {result.get("message", "Ошибка")}'
                    })
                )
            return
        
        # Открытие платного кейса
        if action == 'open_case':
            case_type = data.get('case_type')
            prices = {
                'bomzh': '50000',
                'voin': '200000',
                'legend': '1000000',
                'mythic': '5000000'
            }
            
            price = prices.get(case_type)
            if not price:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'case_result',
                        'html': '❌ Неверный тип кейса'
                    })
                )
                return
            
            result = db.open_paid_case(user_id, case_type, price)
            if result['status'] == 'success':
                skin = result['skin']
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 72px; margin-bottom: 20px; animation: scaleIn 0.5s;">✨</div>
                        <div style="font-size: 28px; font-weight: 800; margin-bottom: 15px; background: linear-gradient(135deg, #667eea, #764ba2); -webkit-background-clip: text; -webkit-text-fill-color: transparent;">{skin['name']}</div>
                        <div style="font-size: 20px; margin-bottom: 15px; color: rgba(255,255,255,0.7);">{skin['rarity']}</div>
                        <div style="font-size: 36px; font-weight: 800; color: #f6d365;">{format_number(skin['price'])} GRAM</div>
                    </div>
                """
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'case_result',
                        'html': html
                    })
                )
            else:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'case_result',
                        'html': f'❌ {result.get("message", "Ошибка")}'
                    })
                )
            return
        
        # Массовое открытие кейсов
        if action == 'open_mass_case':
            case_type = data.get('case_type')
            count = data.get('count', 10)
            
            result = db.open_multiple_cases(user_id, case_type, count)
            if result['status'] == 'success':
                profit = Decimal(result['total_value']) - Decimal(result['total_price'])
                profit_text = f'+{format_number(str(profit))}' if profit > 0 else format_number(str(profit))
                profit_color = '#34c759' if profit > 0 else '#ff3b30'
                
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 64px; margin-bottom: 20px;">🎉</div>
                        <div style="font-size: 24px; font-weight: 700; margin-bottom: 20px;">Открыто {count} кейсов!</div>
                        <div style="background: rgba(255,255,255,0.1); border-radius: 20px; padding: 20px; margin-bottom: 15px;">
                            <div style="display: flex; justify-content: space-between; margin-bottom: 10px;">
                                <span>💰 Потрачено:</span>
                                <span style="font-weight: 700;">{format_number(result['total_price'])} GRAM</span>
                            </div>
                            <div style="display: flex; justify-content: space-between; margin-bottom: 10px;">
                                <span>💎 Получено:</span>
                                <span style="font-weight: 700; color: #f6d365;">{format_number(result['total_value'])} GRAM</span>
                            </div>
                            <div style="display: flex; justify-content: space-between; margin-top: 15px; padding-top: 15px; border-top: 1px solid rgba(255,255,255,0.1);">
                                <span>📊 Результат:</span>
                                <span style="font-weight: 800; color: {profit_color};">{profit_text} GRAM</span>
                            </div>
                        </div>
                    </div>
                """
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'mass_case_result',
                        'html': html
                    })
                )
            else:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'mass_case_result',
                        'html': f'❌ {result.get("message", "Ошибка")}'
                    })
                )
            return
        
        # Продажа скина
        if action == 'sell_skin':
            skin_id = data.get('skin_id')
            result = db.sell_skin(user_id, skin_id)
            if result['status'] == 'success':
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 64px; margin-bottom: 20px;">💰</div>
                        <div style="font-size: 20px; margin-bottom: 15px;">Скин продан!</div>
                        <div style="background: rgba(255,255,255,0.1); border-radius: 20px; padding: 20px;">
                            <div style="margin-bottom: 10px; color: rgba(255,255,255,0.7);">{result['skin_name']}</div>
                            <div style="font-size: 32px; font-weight: 800; color: #f6d365;">+{format_number(result['amount'])} GRAM</div>
                        </div>
                    </div>
                """
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'sell_result',
                        'html': html
                    })
                )
            else:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'sell_result',
                        'html': f'❌ {result.get("message", "Ошибка")}'
                    })
                )
            return
        
        # Продажа всех скинов
        if action == 'sell_all_skins':
            result = db.sell_all_skins(user_id)
            if result['status'] == 'success':
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 72px; margin-bottom: 20px;">💰💰</div>
                        <div style="font-size: 24px; font-weight: 700; margin-bottom: 15px;">Продано {result['count']} скинов!</div>
                        <div style="background: rgba(255,255,255,0.1); border-radius: 20px; padding: 20px;">
                            <div style="font-size: 36px; font-weight: 800; color: #f6d365;">+{format_number(result['amount'])} GRAM</div>
                        </div>
                    </div>
                """
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'sell_all_result',
                        'html': html
                    })
                )
            else:
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'sell_all_result',
                        'html': f'❌ {result.get("message", "Ошибка")}'
                    })
                )
            return
        
        # Активация промокода
        if action == 'activate_promo':
            code = data.get('code')
            success, msg, amount = db.use_promocode(user_id, code)
            
            if success:
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 64px; margin-bottom: 20px;">🎫</div>
                        <div style="font-size: 24px; font-weight: 700; margin-bottom: 10px;">Промокод активирован!</div>
                        <div style="font-size: 32px; color: #f6d365;">+{format_number(amount)} GRAM</div>
                    </div>
                """
            else:
                html = f"""
                    <div style="text-align: center; padding: 20px;">
                        <div style="font-size: 48px; margin-bottom: 20px;">❌</div>
                        <div style="font-size: 20px;">{msg}</div>
                    </div>
                """
            
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'promo_result',
                    'success': success,
                    'message': msg,
                    'html': html
                })
            )
            return
        
        # Админ команды
        if action == 'admin':
            if not db.is_admin(user_id):
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'admin_result',
                        'message': '❌ Нет прав администратора'
                    })
                )
                return
            
            admin_cmd = data.get('command')
            
            # Получение статистики
            if admin_cmd == 'get_stats':
                stats = db.get_stats()
                promocodes = db.get_all_promocodes()
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'admin_stats',
                        'total_users': stats['total_users'],
                        'today_users': stats['today_users'],
                        'total_balance': stats['total_balance'],
                        'total_promos': len(promocodes)
                    })
                )
                return
            
            # Действия с балансом
            if admin_cmd == 'balance_action':
                admin_action = data.get('admin_action')
                target_id = data.get('user_id')
                amount = data.get('amount', '0')
                
                if admin_action == 'give':
                    success, msg, _ = db.update_balance(target_id, amount)
                    message_text = f"✅ Выдано {format_number(amount)} GRAM" if success else msg
                
                elif admin_action == 'take':
                    success, msg, _ = db.update_balance(target_id, '-' + amount)
                    message_text = f"✅ Списано {format_number(amount)} GRAM" if success else msg
                
                elif admin_action == 'reset':
                    success, msg, old_balance = db.reset_balance(target_id)
                    message_text = f"✅ Баланс обнулен (было {format_number(old_balance)} GRAM)" if success else msg
                
                else:
                    message_text = "❌ Неизвестное действие"
                
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'admin_result',
                        'message': message_text
                    })
                )
                return
            
            # Создание промокода
            if admin_cmd == 'create_promo':
                code = data.get('code')
                amount = data.get('amount')
                uses = int(data.get('uses', 0))
                
                success, msg, promo = db.create_promocode(code, amount, uses)
                
                if success:
                    message_text = f"✅ Промокод {code} создан!\n💰 {format_number(amount)} GRAM\n📊 Использований: {'∞' if uses == 0 else uses}"
                else:
                    message_text = msg
                
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'admin_result',
                        'message': message_text
                    })
                )
                return
            
            # Рассылка
            if admin_cmd == 'broadcast':
                text = data.get('text')
                users = db.get_all_users()
                
                sent = 0
                failed = 0
                
                for user in users:
                    try:
                        await bot.send_message(user['user_id'], text, parse_mode="HTML")
                        sent += 1
                        await asyncio.sleep(0.05)
                    except:
                        failed += 1
                
                await message.answer_web_app_query(
                    json.dumps({
                        'type': 'admin_result',
                        'message': f"✅ Рассылка завершена!\n📨 Отправлено: {sent}\n❌ Ошибок: {failed}"
                    })
                )
                return
    
    except Exception as e:
        logger.error(f"Ошибка обработки данных из Mini App: {e}")
        try:
            await message.answer_web_app_query(
                json.dumps({
                    'type': 'error',
                    'message': f'❌ Ошибка: {str(e)}'
                })
            )
        except:
            pass

# ====== ЗАПУСК ======
async def main():
    scheduler.add_job(cleanup_job, IntervalTrigger(seconds=30))
    scheduler.add_job(cleanup_transactions_job, IntervalTrigger(hours=24))
    scheduler.start()
    
    asyncio.create_task(cleanup_locks_task())
    
    logger.info("✅ Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())