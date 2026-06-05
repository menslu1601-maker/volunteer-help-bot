# Диаграмма компонентов (рисунок 5)

Разрабатываемая система **VolunteerLinkBot** имеет **многослойную архитектуру**. Ключевые компоненты показаны на диаграмме компонентов UML ([`component-diagram.puml`](component-diagram.puml)).

> **Примечание.** Вариант с Django MVT + DRF (рисунок 6 из примера ReserveIT) к данному проекту **не применяется**: нет веб-сервера Django, серверный рендеринг и JSON API для мобильных клиентов. Клиент — **Telegram**; серверная часть — **асинхронный бот** на Python (aiogram 3).

---

## Головной компонент — точка входа (`main.py`)

Инициализирует и запускает приложение:

| Задача | Реализация |
|--------|------------|
| Загрузка конфигурации | `config.py` / `.env` (`BOT_TOKEN`, `DATABASE_URL`, …) |
| Подключение к БД | фабрика сессий `db/session.py`, bootstrap админов и справочников |
| Регистрация роутеров | `handlers/setup_routers()` — все модули обработчиков |
| Middleware | `DbSessionMiddleware` (сессия на апдейт), `ThrottlingMiddleware` |
| Планировщик | `APScheduler` → `workers/notifications.py` (очередь уведомлений) |
| Команды меню | `setup_bot_commands()` — список `/start`, `/slots`, … |
| Цикл работы | `Dispatcher.start_polling()` — приём обновлений Telegram |

---

## Слой представления (взаимодействие с пользователем)

| Компонент | Назначение |
|-----------|------------|
| **handlers** | Обработка команд, сообщений и callback-кнопок (роутеры aiogram) |
| **keyboards** | Reply- и inline-клавиатуры, тексты кнопок меню |
| **states.py** | Состояния FSM (регистрация, заявка, админ-формы) |

Модули handlers: `common`, `registration`, `helpdesk`, `volunteer`, `coordinator`, `admin`, `profile_settings`, `delete_profile`, `menus`.

---

## Слой бизнес-логики (`services`)

Сервисы изолируют правила предметной области от Telegram-обработчиков:

- пользователи и роли — `user_service`;
- заявки на помощь — `help_request_service`;
- записи на смены — `registration_service`, `event_service`;
- отзывы и баллы — `review_service`, `rating_service`;
- отложенные уведомления — `notification_service`;
- валидация ввода — `validation.py`.

---

## Слой данных

| Компонент | Назначение |
|-----------|------------|
| **models** | ORM-модели SQLAlchemy (`tables.py`, перечисления `enums.py`) |
| **db** | Подключение к PostgreSQL, async-сессии, Alembic-миграции |
| **PostgreSQL** | Внешнее хранилище `volunteer_bot` |

---

## Фоновые задачи (`workers`)

Компонент `notifications` периодически отправляет записи из таблицы `notification_jobs` (отзывы, лист ожидания, повышение уровня).

---

## Внешние сущности

| Сущность | Роль |
|----------|------|
| **Пользователь Telegram** | Инициатор команд и сообщений |
| **Telegram API** | Транспорт обновлений и ответов |
| **PostgreSQL** | Персистентное хранение данных |

---

## Поток обработки запроса (кратко)

1. Пользователь отправляет сообщение в Telegram.
2. **Telegram API** доставляет update в **handlers** (через polling).
3. **Middleware** открывает сессию БД и применяет throttling.
4. **Handler** вызывает **service**, тот работает с **models** / **db**.
5. Ответ формируется через **keyboards** и уходит в Telegram.
6. **Scheduler** независимо обрабатывает очередь **notification_jobs**.

---

## Подпись к рисунку (пример)

> *Рис. 5 — Диаграмма компонентов Telegram-бота VolunteerLinkBot: точка входа `main.py`, слой обработчиков, бизнес-логики, доступа к данным и внешние системы (Telegram API, PostgreSQL).*

---

## Рендер

PlantUML Preview → [`component-diagram.puml`](component-diagram.puml)
