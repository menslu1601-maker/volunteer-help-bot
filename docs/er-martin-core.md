# Модель «сущность — связь» (нотация Дж. Мартина) — ядро

Логическая ER-модель **ядра** базы данных Telegram-бота **VolunteerLinkBot** в стиле **Information Engineering** (Дж. Мартин, Crow’s Foot / IDEF1X). Имена таблиц и полей совпадают с PostgreSQL и моделями SQLAlchemy (`app/models/tables.py`).

## Файлы

| Файл | Назначение |
|------|------------|
| [`er-martin-core-compact.puml`](er-martin-core-compact.puml) | **Рекомендуется для диплома:** 9 таблиц, **5 линий к `users`** (связи на уровне таблиц) |
| [`er-martin-core.puml`](er-martin-core.puml) | Тот же состав; больше линий (по каждому FK) — для справки |
| [`er-martin.puml`](er-martin.puml) | Полная модель (все таблицы БД) |
| [`er-martin.md`](er-martin.md) | Описание полной модели |

**Рендер диаграммы:** PlantUML Preview в редакторе или [plantuml.com](https://www.plantuml.com/plantuml/uml).

**Оформление таблиц на рисунке:** прямоугольники с острыми углами; в шапке — имя таблицы (`users`); поля с типами PostgreSQL; слева или в строке — `PK`, справа — `«FK»`, `«UK»` (вариант 1 из макета `organizations`).

---

## Принципы нотации Мартина (IE / IDEF1X)

| Понятие | Смысл |
|---------|--------|
| **Сущность** | Объект предметной области с множеством экземпляров; на диаграмме — таблица БД (`users`, `help_requests`, `event_slots`). |
| **Первичный ключ (PK)** | Уникальный идентификатор строки, обычно `id`. |
| **Внешний ключ (FK)** | Поле-ссылка на PK родительской таблицы; задаёт связь и ссылочную целостность. |
| **Несущая связь (1:N)** | У дочерней таблицы свой суррогатный PK (`id`); FK **не** входит в PK. Примеры: `help_requests` → `users`, `registrations` → `event_slots`. |
| **Связь 1:0..1** | Не более одной дочерней записи на родителя. Пример: `help_request_reviews` — один отзыв на заявку (`help_request_id` UNIQUE). |
| **Кардинальность** | На линии связи: «один» (`\|\|`) со стороны родителя, «ноль или много» (`o{`) или «ноль или один» (`o\|`) — со стороны потомка. |

В классической IDEF1X зависимые сущности с составным PK иногда рисуют со скруглёнными углами. В ядре диплома все таблицы — с независимым `id`; на рисунке допустимы прямоугольники с пометками `«PK»` / `«FK»` (как в физической ER-модели).

Полная БД дополнительно содержит **ассоциативные** таблицы с составным PK (`user_skills`, `slot_skill_requirements`) — см. `er-martin.puml`.

---

## Состав ядра (9 таблиц)

### 1. Пользователь и справочники

| Таблица | Назначение | Ключевые поля |
|---------|------------|----------------|
| `users` | Учётная запись Telegram | `telegram_id` (UK), `account_kind`, `display_name`, `district`, `consent_at` |
| `organizations` | НКО / оператор сервиса | `name`, `slug` (UK) |
| `event_types` | Тип мероприятия | `name`, `slug` (UK) |

### 2. Заявки на помощь (основной процесс бота)

| Таблица | Назначение | Связи |
|---------|------------|--------|
| `help_requests` | Заявка нуждающегося | `beneficiary_id` → `users` (обяз.); `helper_user_id` → `users` (NULL до взятия); `status` |
| `help_request_reviews` | Отзыв после выполнения | `help_request_id` → `help_requests` (UK, 0..1); `reviewer_user_id`, `reviewed_user_id` → `users` |
| `rating_ledger` | Журнал баллов помощника | `user_id` → `users`; `delta`, `reason` |

Таблица `help_requests` по роли аналогична связующей **`reservations`** в учебных примерах: связывает двух пользователей (`beneficiary_id`, `helper_user_id`) и хранит атрибуты транзакции (`title`, `status`).

### 3. События и смены

| Таблица | Назначение | Связи |
|---------|------------|--------|
| `events` | Мероприятие НКО | `organization_id` → `organizations`; `coordinator_user_id` → `users`; `event_type_id` → `event_types` (опц.) |
| `event_slots` | Смена (временной слот) | `event_id` → `events`; `starts_at`, `ends_at`, `quota` |
| `registrations` | Запись помощника на смену | `slot_id` → `event_slots`; `user_id` → `users`; `status` |

---

## Схема связей (компактный рисунок)

На [`er-martin-core-compact.puml`](er-martin-core-compact.puml) линии идут **между таблицами** (не от строки к строке). К `users` — **5 связей** (по одной на дочернюю таблицу):

| Дочерняя таблица | Поля FK → `users.id` |
|------------------|----------------------|
| `help_requests` | `beneficiary_id`, `helper_user_id` |
| `help_request_reviews` | `reviewer_user_id`, `reviewed_user_id` |
| `rating_ledger` | `user_id` |
| `events` | `coordinator_user_id` |
| `registrations` | `user_id` |

Остальные связи (без `users`): `help_request_reviews` → `help_requests`; `organizations` / `event_types` → `events`; `events` → `event_slots` → `registrations`.

```
organizations (1) ──< events (N)
event_types   (1) ──< events (N)
users         (1) ──< events (N)

help_requests (N) ──> users (1)          [2 FK в таблице]
help_request_reviews (N) ──> users (1) [2 FK в таблице]
help_request_reviews (0..1) ── help_requests (1)

events (1) ──< event_slots (N) ──< registrations (N) ──> users (1)
rating_ledger (N) ──> users (1)
```

---

## Ограничения целостности (ядро)

| Ограничение | Таблица / поле |
|-------------|----------------|
| Один Telegram-аккаунт — одна запись | `users.telegram_id` UNIQUE |
| Один отзыв на заявку | `help_request_reviews.help_request_id` UNIQUE |
| Одна активная запись на смену для пользователя | `registrations`: UNIQUE (`slot_id`, `user_id`) |
| Слаг организации и типа события уникален | `organizations.slug`, `event_types.slug` UNIQUE |

---

## Соответствие диаграмме вариантов использования

| Вариант использования | Таблицы ядра |
|------------------------|--------------|
| Зарегистрироваться | `users` |
| Создать / закрыть заявку | `help_requests` |
| Оценить помощника | `help_request_reviews`, `rating_ledger` |
| Взять / отметить выполненной заявку | `help_requests` |
| Записаться на смену | `registrations`, `event_slots` |
| Управлять событиями и сменами | `events`, `event_slots`, `organizations`, `event_types` |

---

## Что вынесено в полную модель

В `er-martin.puml` дополнительно: `user_roles`, `skills`, `user_skills`, `check_ins` (чек-ин в UI отключён), `notification_jobs`, `audit_logs`, `shift_reviews` и др. Для главы диплома достаточно ядра из девяти таблиц; полная схема — в приложении при требовании кафедры.

---

## Подпись к рисунку (пример)

> *Рис. X — ER-модель ядра базы данных `volunteer_bot` в нотации Information Engineering (Дж. Мартин): физический уровень, имена таблиц и атрибутов соответствуют реализации в PostgreSQL.*
