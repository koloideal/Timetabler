# Timetabler

Telegram-бот расписания НГАЭК: импортирует расписание из Google Sheets, детектит ревизии и рассылает обновления юзерам, чатам и каналам.

## Команды

```bash
just verify        # ruff (F,E9,PLE) + mypy --strict — обязательно перед коммитом
.venv/bin/python -m pytest tests/ -q   # тесты (синхронные, asyncio.run внутри)
just run           # локальный запуск
just migrate       # alembic upgrade head
```

- Runtime: Python 3.13, `uv`, PostgreSQL (asyncpg), aiogram 3 + aiogram-dialog, Dishka DI.
- Конфиг: `secret_data/config.toml` (gitignored). Логи: `secret_data/logger-config.json` (tracked, dictConfig, уровень WARNING).

## Архитектура

`domain → application → infrastructure → presentation`, код в `src/timetabler/`.

- `domain/schemas.py` — датаклассы (`Revision`, `ResolvedLesson`, `DaySchedule`, `User`, `GroupChat`…)
- `application/services/` — `poller.py` (цикл опроса), `detection.py` (state-машина ревизий), `broadcast.py` (рассылка + идемпотентность), `lesson_timing.py` (резолвинг слотов/полупар)
- `application/ports/` — протоколы (`ScheduleSender`, `CreatorNotifier`, `ChatDelivery`)
- `infrastructure/` — `sheets/` (Google API через `asyncio.to_thread`), `parsing/grid_parser.py`, `database/` (async SQLAlchemy + DAO), `config/`, `ioc.py` (Dishka: APP-scope бот/клиенты/конфиг, REQUEST-scope сессия/DAO/сервисы)
- `presentation/` — `user_dialogs/` (aiogram-dialog окна), `admin_dialogs/`, handlers, `messages/` (rich-блоки), `telegram/schedule_sender.py`, `middlewares/`

## Ключевые инварианты

- **Ревизии**: `settling → approved → published` (или `pending_approval` при require_confirmation). `edit` требует `stable_polls` стабильных поллов или `max_settle_seconds`; `new` сеттлится сразу. `replace_snapshot` сбрасывает `stable_polls` — не ломать.
- **Полупары** (`kind` pe/kur): явное время → половина `a`/`b` слота. Без времени — полная пара, КРОМЕ случая когда в том же nominal-слоте есть ещё полупара (явная или безвременная): тогда делят слот, a/b по порядку строк. Занятость трекается по половинам (`full_slots` + `taken_halves` + `half_partners`).
- **Нумерация пар**: в таблице № = номер слота (`lesson.slot`), не позиция в листе; строки сортируются по слоту (хронологически). Нет слота (overflow/no_slot) → fallback на позицию, нет позиции → «–».
- **Парсер**: расписание занимает колонки A..I (`main_columns` = 9, правее — служебный буфер), набор подгруппы = `(subgroup, time, teacher, audience)`. Набор подгруппы = «живой» только при преподе или времени; одинокая аудитория в чужом наборе (стр. «35» в кол. I) — общая аудитория строки, сливается в оставшуюся entry (`aud or other_aud`), фантомную подгруппу не создаёт. «нет» в ячейке препода (`absent_teacher_values`) = у этой подгруппы пары нет: соседняя подгруппа остаётся отдельной entry со своим номером (не схлопывается в «всю группу»), аудитория из «нет»-набора не заимствуется. Повторный заголовок документа (`boundary_pattern`: «расписание…»/«номер группы» в кол. A ПОСЛЕ первой группы) обрезает грид — в листе может лежать второй, мусорный блок расписания. `gap_reset_rows` (6) подряд пустых строк сбрасывает контекст группы — оторванный хвост заметок не липнет к последней группе. Латиница без кириллицы в колонке предмета (после первой группы) = конец документа — под листом лежат чужие заметки.
- **Дифф ревизий** (`compute_diff`): группа считается изменённой только если изменились ИСХОДНЫЕ данные (позиция, подгруппа, предмет, препод, ауд., явное время) — резолвнутые тайминги не сравниваются, а одинаковые sg1+sg2 схлопываются в целую группу. Иначе любая правка резолвера/парсера рассылает «обновление» всем. `kind="new"` только когда нет published на эту дату.
- **Латентность**: пока есть `settling`-ревизия, поллер идёт с интервалом `settle_poll_seconds` (15с) и опрашивает её дату даже вне окна дней — иначе 2 стабильных полла × 3 мин = 6+ мин задержки.
- **Доставка**: канал — всегда новое сообщение + удаление старого (не edit, иначе нет уведомлений). ЛС/чаты — старое сообщение группы удаляется сразу после отправки нового по этой группе. Flood-wait ретраится в `TelegramScheduleSender._retry`.
- **Логи**: root = WARNING, но логгер `events` (INFO) пишет ключевые события (детект ревизии, рассылка: каналы/чаты/юзеры/ошибки/латентность) — их смотреть `journalctl -u timetabler | grep -E '🔎|📬|📤'`.
- **Массовая рассылка** (`📣 Рассылка` в админке): `AudienceService` (REQUEST) резолвит аудиторию (все / курсы / специальности / группы / `min_groups` — юзеры с >N подписок `len(groups)+main_group`, N вводится на шаге `bc_min_input`, в `spec.values[0]`; ± групповые чаты — для min_groups чаты с >N study_groups; каналы НИКОГДА; баненные пропускаются, mute не учитывается), `MassBroadcastService` (APP, синглтон) гоняет её фоновой `asyncio`-таской через `copy_message`/`copy_messages` (альбомы собираются по `media_group_id` в `bc_src_msgs`, едут одним вызовом) из чата админа с паузой `send_interval_seconds` и ретраем flood-wait. Одна рассылка за раз. Запланированная рассылка персистится в `scheduled_broadcasts` (резолвнутые user/chat ids), `restore()` в `__main__` поднимает её после рестарта — просроченная отправляется сразу; строка удаляется при старте отправки или отмене. `CancelledError` в `_run_scheduled` НЕ трактуется как отмена (это шатдаун) — пробрасывается наружу, строка остаётся для restore; `cancel()` ставит `finished_at` и гасит таску спящей рассылки сразу. Курс/специальность — `domain/groups.py`: курс из алиаса «N курс» (fallback `7 - последняя цифра`), специальность = первая цифра номера группы.
- **Отчёты креатору**: после каждой публикации ревизии (с апрувом и без) `BroadcastService._publish` шлёт `PublishReport` (день, тип, группы, латентность, доставка по каналам/чатам/юзерам, ошибки + дифф для правок / состав для нового). Ошибки парсинга/валидации/доступа к таблице/конфликты слотов уходят в ЛС через `notify_error` — текст обрезается (`shorten`, ≤500 симв.), дубли подавляются (в detection `_report_once`, в poller `_errors`, в notifier TTL 30 мин).
- **Стата админки**: `users.last_seen_at` обновляется в `CheckBanMiddleware` на cache-miss (раз в ~60с на юзера, не чаще). `ActivityStatsMiddleware` (outer на message + callback_query) инкрементит `users.button_clicks` (любой callback) и `users.start_count` (только `/start`) через `UsersDAO.bump_activity`; топ активных (`top_active` по сумме) выводится в `format_admin_stats`, поля — в карточке юзера, сортировка «🖱 по нажатиям» — в `users_list`. Дашборд главного экрана — `format_admin_stats` (чистая функция): total/баны/мьют, активные и новые за 24ч/7д, топ-5 групп по подпискам (`unnest(groups)`), чаты/каналы active/total, последняя published-ревизия.
- **Поиск по расписанию** (🔍 в юзер-меню): три вида — 🎓 группа (разовый просмотр без подписки, тот же `group_messages` mode="a" compact), 👤 препод, 🚪 аудитория; `domain/browse.py` — индексы по `DaySchedule` (преподы, эффективные аудитории = `lesson.audience or base`, pe без ауд.), дедуп по (группа,позиция,предмет,препод,ауд,время) и сорт по start; рендер `format_browse_schedule` (4 кол., препод → ауд.·время / ауд. → препод в предмете + время). Шага выбора дня нет: в `browse_pick` тумблеры «Сегодня»/«<след. учебный день>» (дефолт сегодня; если на след. день нет расписания — алерт, тумблер не переключается). `browse_date` в dialog_data, fallback — today.
- **Скрытие дня** (`published → hidden`): если у даты есть published, а в шапке дата стала невалидной (не распозналась или раньше целевой), `DetectionService._withdraw` переводит все published этой даты в `hidden`, удаляет settling/pending_approval, ставит `last_hash` на текущий грид и пишет креатору. Дата позже целевой (лист перешёл на следующую неделю) день НЕ скрывает. Поллер каждый цикл опрашивает скрытые даты и зовёт `BroadcastService.withdraw_day` — удаляет все `sent_messages` даты, кроме ЛС креатора (идемпотентно, переживает рестарт). `day_schedule(for_date, viewer_id)` отдаёт hidden только креатору, с плашкой `hidden_note`. Когда дату вернули, published нет → ревизия `new` → полная рассылка заново.
- **Идемпотентность рассылки**: `deliveries` (unique per revision+kind+chat) + `sent_messages` (dedup по группам). Повторный `_publish` не дублирует.
- **Telegram-ошибки**: `TelegramForbiddenError`/migrate → `forbidden=True` → чат дизейблится; `TelegramBadRequest` → `failed`, чат НЕ дизейблится. DM: forbidden → `users.bot_blocked=True` (юзер выпадает из рассылок, снимается при любом его возвращении через `get_or_create`); текст ошибки пишется в `deliveries.error` (generic-ошибки — с хвостом трейсбека, `_err_text`), `send_group_schedule` возвращает `ChatDelivery` (не int).
- **Поллер** (`PollerConfig`): heartbeat `poller.last_successful_poll_at` пишется до mid-commit каждого успешного цикла; простой >`heartbeat_alert_seconds` (10мин, после старта бота тоже) → алерт креатору раз в час. Ночь (23:00–06:00 Минск) — интервал `night_poll_seconds` (15мин), кроме settling. Джанитор раз в сутки: `sent_messages` с for_date старше 30д, `deliveries` с sent_at старше 30д.
- **Массовые правки**: edit с changed >= `mass_change_min_groups` (5) И доля >= `mass_change_threshold` (0.5) → `pending_approval` даже без require_confirmation. Аномалия «все записи — кураторский час» → алерт креатору (не блокирует). Пустой документ/падение групп блокируется `_is_sane` (уже было).
- **Стата дашборда**: `StatsService.dashboard` — UserStats + failed-доставки 7д + медиана latency (percentile_cont по published-detected за 30д) + возраст heartbeat. `format_admin_stats` — чистая функция.
- **Browse-поиск**: в browse_pick можно печатать текст — кнопки фильтруются `fuzzy_match` (substring case-insensitive + levenshtein ≤1–2 по токенам, ё=е). Запрос сбрасывается при смене вида/дня и кнопкой.
- **Golden-тесты**: `tests/fixtures/sheet_wd*.json` — снапшоты боевых листов недели 23.11–28.11 (сняты 27.11, содержат кейс цепочки 2123 на 26.11). `golden_sheets_test.py` гоняет parse+resolve по всем 6.
- **Лог чатов**: `ChatLogMiddleware` (`dp.message.outer_middleware`) пишет каждое сообщение зарегистрированных `group_chats` в `chat_messages` (текст как `html_text`, file_id/имя/размер медиа, sender из `from_user` или `sender_chat`). Своя короткая транзакция как в CheckBan; сообщения самого бота пропускаются. Экспорт в админке — `chat_log` окно: страницы по `ChatLogService.PAGE_SIZE` (200, page 0 = новейшие), `render_chat_html` встраивает фото/стикеры как base64 (≤5МБ файл, ≤60 шт., ≤20МБ суммарно).
- **Обсуждение канала**: при добавлении бота админом канала Telegram сам добавляет его в linked discussion group — `my_chat_member` приходит с type=supergroup. Фильтр: `bot.get_chat(...).linked_chat_id is not None` → чат НЕ регистрируется (и существующая запись удаляется). На старте `_prune_dead_chats` сносит чаты с `linked_chat_id` и чаты, куда `get_chat` не проходит (TelegramAPIError) — самолечение застрявших записей. Плюс кнопка «🗑 Удалить» в chat_detail (leave_chat + remove row).
- **Лог чатов и privacy**: `chat_messages` пишется только если бот ВИДИТ сообщения — при включённом privacy mode (BotFather `/setprivacy`) Telegram не шлёт боту обычные сообщения: нужен Disable + перевход бота в группу ИЛИ админка бота в чате.
- **Директория преподов**: `known_teachers` (name PK) — постоянная база, засеяна из всех `timetable_revision_entries` (миграция 20) и пополняется в `RevisionsDAO.create/replace_snapshot` (`_touch_teachers`). Пикеры онбординга/подписки = `merged_teacher_index` (живые today+next ∪ директория, минус `absent_teacher_values`); browse-поиск остаётся дневным.
- **Псевдо-препод физры**: `PE_TEACHER_NAME` («🏃 Преподаватель физры», `domain/browse.py`). `lesson_teacher(l)` приписывает pe-уроки без teacher этому имени — `lessons_for_teacher`, `day_teachers`, `_changed_teachers` работают как для обычного препода: все физруки выбирают общий пункт в онбординге (пинан первым в `_teacher_index`), видят ВСЕ пары физры и получают обновления. В `known_teachers` не пишется (pe-entries имеют teacher=NULL).
- **Фидбек-резолвер**: ответ админа резолвится через `feedback_links` (БД: copy_message_id → user_id + original_message_id — переживает рестарт и даёт reply на исходное сообщение юзера через `copy_to(reply_parameters)`). Reply на хедер тоже работает — хедер сам ответ на копию, `replied.reply_to_message.message_id` → та же строка DAO. Fallback — `(id NNN)` в тексте хедера «✉️ Обратная связь» (чистый regex `resolve_feedback_target` в menu.py). Фильтр пропускает любые reply — хендлер тихо игнорирует нефидбек. Хедер шлётся reply на копию через `notify_creator(reply_to_message_id)`.
- **View-сообщения расписания**: присланные по кнопкам «📅» и browse-просмотры помечаются кнопкой «◀️ Меню» (`with_home_button`, callback `view:home` → RESET_STACK в main) и трекаются в `dialog_data["view_msg_ids"]` ПО КЛЮЧУ (`sched:<дата>` / `browse:<дата>:<kind>:<item>`) — повторный показ удаляет только тот же просмотр, другие даты/группы остаются для сравнения (`_send_view_messages`). `on_subgroup_mode` при edit сохраняет home-кнопку (`has_home_button`). `notifier.send_rich_message` возвращает `Message` (нужен id для трекинга).
- **Роль юзера**: кнопка «👤» в `teachers` показана любой роли (у студента — «👤 Я — преподаватель»); `_apply_self_teacher` вне онбординга ставит и `self_teacher`, и `role=teacher` через `set_role`. В онбординге `teacher_self` имеет «Назад» к `role_pick`. Кнопка след. дня — честная дата `_day_btn_label` («📅 Пн, 08.12»), в меню и `browse_day`.
- **Админка юзеров**: `users_list` сортируется по `last_seen_at` desc; карточка показывает last_seen/notifications/bot_blocked; «🗑 Удалить» с confirm (`user_del_confirm`, `users_dao.delete`) — чистая перерегистрация, креатора удалить нельзя; в `group_users` ⭐ помечает основную группу. Экран «⚠️ Ошибки» (`delivery_errors`) — последние 50 failed `deliveries` кнопками с пагинацией и фильтрами «Все» / «🚫 Заблокировали + ❌ Ошибки» (forbidden в тексте ошибки; dm-кнопки показывают @username); деталка `delivery_error_detail` — переход в карточку юзера (kind=dm) и удаление записи (`deliveries_dao.delete`). Кнопки юзеров помечаются `_user_icons`: 🔴 бан, 🚫 заблокировал бота, 🔕 без звука. В `schedule_day` — статус ревизии даты + кнопки аппрув/реджект для `pending_approval`. Дашборд: топ-5 групп + топ активных, кнопка «🔄 Обновить» перезапускает геттер, внизу курсивом время обновления. `UserStats.top_teachers` считается, но не показывается.
- **Админ-поиск юзеров**: `user_query` в `dialog_data` фильтрует `users_list` (`fuzzy_match` по username + substring по user_id); сброс кнопкой. Из `group_users` (подписчики группы) «Назад» юзера возвращает туда — цель в `dialog_data["user_detail_back"]`.
- **Время**: вся бизнес-логика — `Europe/Minsk` через `app_config.revisions.update_timezone` (`schedule_today`, `_update_label`, `_now_info`). `detected_at`/`settled_at`/`sent_at` — tz-aware UTC в БД, это норма.

## aiogram-dialog грабли

- `manager.start(state, data=...)` кладёт в `start_data` (read-only), НЕ в `dialog_data`. Читай оба: `dialog_data` → fallback `start_data`.
- Геттеры вызываются на каждый рендер — без сайд-эффектов (`switch_to`, запись `dialog_data` — в on_click/on_start).
- `Multiselect` хранит отмеченные id как **строки**; префилл — `[str(g)]`, один раз на контекст (флаг в `dialog_data`), иначе перезапишешь клики.
- Select `item_id` летит в `callback_data` = `<intent_id>\x1D<widget_id>:<item_id>` — лимит **64 байта** суммарно: intent_id ~6 симв. + разделитель = **~7 байт оверхеда aiogram-dialog**, дальше префикс виджета. Бюджет на item_id ≈ 64 − 7 − len(«<widget_id>:») → держать ≤ 39 байт (кириллица 2/симв., эмодзи 4). Превышение → `BUTTON_DATA_INVALID`, окно не рендерится вовсе.
- Онбординг: юзер в БД создаётся только по `complete_onboarding` (`_finish_onboarding` — клик по группе на pick_main сразу завершает и кидает в main; «➡️ Пропустить» показана только преподам — курируемая опциональна). До этого состояние в `dialog_data` (`pending_main`, `pending_groups`, `onboarding`). Выбор доп. групп из онбординга убран — `groups`-окно только из главного меню; ветка онбординга в `on_groups_done` оставлена для юзеров mid-flow.

## Деплой

Сервер `home` (ssh alias): репо `~/bots/Timetabler`, сервис `timetabler.service`, venv `.venv`.

```bash
git push origin main
ssh home 'cd ~/bots/Timetabler && git pull && .venv/bin/alembic upgrade head \
  && sudo -n systemctl restart timetabler && systemctl is-active timetabler'
```

Алиасы групп (`study_groups.alias`) правятся SQL напрямую в проде — подхватываются без рестарта.

## Прочее

- Без `assert` на продакшен-путях — явные проверки/`RuntimeError` (код может идти с `-O`).
- Секреты — только в `secret_data/` (gitignored кроме `logger-config.json`), ничего не коммитить.
- `CheckBanMiddleware` кэширует бан-статус на 60с (`_TTL_SECONDS`).

## Бэкапы

Крон на Pi (`30 4 * * *`): `~/backups/timetabler/backup.sh` — pg_dump -Fc в `~/backups/timetabler/daily` (14 шт.) + weekly по воскресеньям (8 шт.), лог `backup.log`. Аутентификация — `~/.pgpass` (chmod 600). Восстановление: `createdb x && pg_restore -d x --no-owner file.dump` (createdb — через `sudo -u postgres`, у kolo нет CREATEDB).

## Подписки на преподавателей и обратная связь

- `users.teachers` — подписки на преподов (точное имя из таблицы). В `_publish` dm-доставка учитывает и группы, и преподов: `_changed_teachers` сравнивает набор занятий препода между ревизией и parent (kind=new → все преподы изменились). Дедуп в `sent_messages.groups` с префиксом `t:<имя>` — не смешивать с номерами групп. Рендер — `send_teacher_schedule` → `format_browse_schedule`.
- Закреп в ЛС убран полностью (кнопка, `_apply_user_pins`, тогл) — старые пины умирают сами при замене сообщений. Пин в групповых чатах остаётся.
- **XLSX-рассылка** (`users.xlsx_recipient`, тогл в карточке юзера + список «📊 XLSX-получатели» в админке): в конце `_publish` `_send_xlsx_recipients` экспортирует гуглотаблицу через `SheetsService(SheetSourcesDAO(session), sheets_client)` — клиент инжектится в BroadcastService, сервис строится на session паблиша, не request-scope. Подпись: дата, «Обновлено», `Изменение №N` = `count_published(for_date) − 1` ПОСЛЕ `update_fields(status=published)` (kind=new → 0, первая правка → 1). Бан/`bot_blocked` отфильтрованы запросом; forbidden при отправке → `bot_blocked=True`. Ошибки — через `notify_error`, не роняют publish.
- **Сериализация юзера**: `SerializeUserMiddleware` (dp.update, после бан-чека) — апдейты одного юзера обрабатываются последовательно через asyncio-lock. Очередь на уровне приложения (не держит коннекты) вместо очереди на row-lock в БД (держит коннекты пула). Не снимать.
- **Порядок записей**: в хендлерах записи в `users` — ПОСЛЕДНИМИ, после всех Telegram-вызовов (drop сообщений и т.п.): row-lock живёт от первой записи до конца транзакции запроса, которая коммитится только после всей обработки апдейта включая рендеры.
- **Транзакции и локи**: row-lock на `users` нельзя держать через обработку апдейта — апдейт с `UPDATE users` (тогл подгруппы и т.п.) блокирует всех остальных, кто пишет в ту же строку, а каждый заблокированный держит коннект пула → каскадное исчерпание пула (инцидент 28.11). `CheckBanMiddleware` поэтому делает бан-чек + `last_seen` в собственной сессии напрямую от APP-scope `sessionmaker` (коммит за миллисекунды на отдельном коннекте). Вложенный REQUEST-scope НЕ работает для этого — он разделяет сессию с основной обработкой, и лок живёт дальше (проверено инцидентом 28.11 №2). Backstop на сервере: `ALTER DATABASE timetabler SET idle_in_transaction_session_timeout = '60s'` — postgres сам убивает зависшие транзакции. Любые новые записи в `users` — только короткими транзакциями без вызовов Telegram внутри.
- Обратная связь (✉️ в юзер-меню): сообщение копируется креатору с шапкой (юзер/группы/преподы) и кнопкой бана (`fb:ban:`). Креатор отвечает **reply на пересланное сообщение или на хедер** — маппинг copy_message_id→(user_id, original_message_id) в таблице `feedback_links` (переживает рестарт; `ManageableChatsService`/`_feedback_map` в памяти убраны — мутабельные глобалы запрещены, состояние только в БД или APP-scope сервисах через Dishka).
- Админка: «✉️ Написать» в карточке юзера (copy_message любого контента); вкл/выкл групповых чатов; в дне расписания «📤 Дослать всем» (`resend_day`: ресет dm/chat-доставок + `_publish(force_all_groups=True)`, дедуп по sent_messages — дублей нет) и «🔄 Перепарсить» (сброс last_hash — полный редетект на следующем опросе).
- Отложенная массовая рассылка: `MassBroadcastService.schedule(run_at)` — таск спит до run_at; `active()` = только отправляющие (`sending=True`), `scheduled()` = спящие. Если в момент старта идёт другая — отменяется с уведомлением. В памяти, рестарт теряет.

## Роли юзеров и UX-семантика (миграция 000000000018)

- `users.role` — `student`/`teacher`/NULL (NULL = легаси, ведёт себя как student). Онбординг начинается с `role_pick` («Кто вы?»). Препод выбирает свою фамилию из индекса преподов (fuzzy) → `users.self_teacher` + авто-подписка на себя в `teachers`. Смена фамилии — в разделе «Преподаватели» (для role=teacher).
- Для teacher: шапка меню «👤 Вы: фамилия», виджет сейчас/дальше и кнопки Сегодня/Завтра считаются по `lessons_for_teacher(self_teacher)` + наблюдаемые группы как обычно. Студент — по группам как раньше.
- `users.subgroup_modes` JSONB `{group_id: mode}` — режим подгруппы per-group, `User.mode_for(gid)` (default "a", ключ удаляется при mode="a"). Глобального `subgroup_mode` больше нет.
- `notifications_enabled` — ЗВУК, а не участие в рассылке: юзер с выключенным тоглом получает всё с `disable_notification=True` (параметр `silent` в send_group/teacher_schedule). Из рассылки исключаются только banned/bot_blocked. Полного opt-out нет — только отписка от групп.
- Дифф в dm-обновлениях: для kind=edit юзеру передаётся `diff_lines` его группы — рендерится italic-параграфом после заголовка (➕/➖/✏️, cap 6 строк).
- «Нет расписания» больше не тупик: алерт объясняет, что расписание придёт автоматически (NO_SCHEDULE_ALERT).
