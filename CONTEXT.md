# Timetabler domain glossary

## Schedule Admin

**Schedule Admin** — пользователь, ответственный за качество исходного расписания. Это не роль использования бота и не право доступа в `/admin`: student/teacher остаются UX-ролями, а Schedule Admin — независимая ответственность. Schedule Admin получает XLSX каждой опубликованной ревизии и pre-publication anomaly report. Creator всегда является Schedule Admin по умолчанию, даже если его флаг не установлен явно.

## Schedule Anomaly

**Schedule Anomaly** — структурная проблема snapshot расписания, которую можно определить до публикации: пересечение занятий группы по времени, двойное бронирование преподавателя или аудитории, невозможный/невалидный слот, подозрительный документ из одних кураторских часов. Аномалия — факт о расписании, а не текст уведомления; представление отчёта формируется на presentation boundary.

## Anomaly Review Window

**Anomaly Review Window** — настраиваемая creator'ом пауза после стабилизации ревизии с blocking anomalies и перед продолжением publication pipeline. Окно даёт Schedule Admins время исправить таблицу. Если snapshot меняется, ревизия возвращается в settling и окно начинается заново для нового содержимого.
