# T-022 · локальная передача эксплуатации

База c528996. Проект не применён; серверы, DNS, SMTP и живой API не проверялись. Отчёт и BACKLOG ведёт координатор.

## Multipart

В обоих server templates общий client_max_body_size остаётся 5m. Исключения только exact /me/profile/images/avatar/ (5308416 байт = 5МиБ+65536) и /me/profile/images/background/ (10551296 = 10МиБ+65536). Это соответствует LimitProfileImageRequest: запас для multipart boundary/имени файла/CSRF, HTTP headers не входят в лимит тела. Файл по-прежнему проверяет Django: 5/10МиБ, форматы/пиксели/нормализация. Неизвестный kind и другие маршруты увеличения не получают. Изображения в PostgreSQL выдаются через views; прежний /media/404 не публикует storage. Кеш proxy выключен, no-store приложения не заменяется.

Предрелиз: валидные файлы ровно 5/10МиБ с envelope до 65536 доходят до приложения; превышение total body даёт 413 ingress; file+1байт в допустимом envelope отклоняет Django. На обычном POST >5МиБ сохраняется 413. Проверить Content-Length/chunked, CSRF, invalid image, чужого пользователя, no-store по всему пути. Безграничный multipart не допускается.

## Доверие к схеме

Production IngressSecurity проверяет REMOTE_ADDR и FILMOTEKA_TRUSTED_PROXIES перед SECURE_PROXY_SSL_HEADER. ops/gunicorn.conf.py задаёт secure_scheme_headers={} и forwarded_allow_ips="": Gunicorn не переводит wsgi.url_scheme в https до проверки Django. Удаление недоверенного header в Django само по себе не исправило бы уже вычисленную Gunicorn схему. Launcher явно загружает конфигурацию из выпуска.

Включить FILMOTEKA_PRODUCTION=1 и задать точные непосредственные proxy в FILMOTEKA_TRUSTED_PROXIES; при текущем loopback ingress это 127.0.0.1/32. При смене сети адрес подтверждается отдельно. Nginx перезаписывает XFF/X-Real-IP/X-Forwarded-Proto, удаляет Forwarded/X-Forwarded-Host/Port/Protocol/Ssl. Сеть исключает прямой клиентский доступ к Gunicorn; никакого wildcard bind/доверия всей LAN.

Предрелиз: доверенный HTTPS proxy даёт is_secure=True, корректные absolute URL/CSRF/secure cookies. Недоверенный peer с любой комбинацией forwarded headers остаётся insecure и получает redirect. Проверить конфликтующие headers, испорченный XFF и пустой trust-list на реальном пути Gunicorn→Django. Старый HTTP8080 health при production redirect требует согласовать переход на HTTPS с проверкой сертификата/Host; не отключать redirect ради health.

## Отказы входа и очередь

До server blocks установить ops/nginx-observability.conf в nginx http context (например /etc/nginx/conf.d/filmoteka-observability.conf при штатном порядке includes). Без map/log_format шаблоны применять нельзя. Далее nginx -t и согласованный reload. Сейчас ничего не устанавливается.

Login log содержит только timestamp, фиксированный event и status POST403/422/429, без IP, username/email, URI/query/body, cookie, токенов, referer и user agent. Считать отдельно CSRF403, неверные credentials422 и throttle429; порог и получатель алерта определяются на предрелизе. Существующий Nginx error log может содержать URL/адрес: не экспортировать его в поток обезличенных метрик; ограничить доступ/ротацию, санитаризацию согласовать отдельно. Для нового login log включить штатную ротацию *.log и ограничить читателей; не считать сам файл подключённым алертом.

ops/queue-status.py запускать через manage.py shell из того же согласованного выпуска/окружения без shell -x. Вывод: только pending/retrying/eligible и oldest_age_seconds. Это read-only агрегация, без email, job/user IDs, mode, ссылок или содержимого строк; не отправляет письма. Возраст может учитывать отложенные повторы. Существующие account_mail events дают accepted/retry/failed/expired с числовым smtp_code; не добавлять exception text/SMTP message. Следить за ростом/возрастом относительно срока 15мин, retry/failed/expired, состоянием worker. SMTP accepted не доказывает доставку в ящик. Уведомления/расписание этим diff не включены.

## Границы проверки

Ruff check/format и проверка ссылок выполняются локально. Nginx binary и согласованной предрелизной среды в копии нет: nginx -t, реальные 413, TLS/headers, доставка, DNS и API не выполнялись. Последующая локальная проверка ревьюером и оставшиеся критерии приведены в [отчёте T-022](../KB/SECURITY_AUDIT.md).
