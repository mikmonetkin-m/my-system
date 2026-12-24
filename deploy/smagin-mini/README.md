# Развёртывание единого стандарта Reels

Рабочие пути: app.py и index.html → /opt/smagin-mini/; hook-standard.conf → /etc/systemd/system/smagin-mini.service.d/.
Мастер: /root/Claude/shared-skills/huki/HOOK_ENGINEERING.md. Его читает hook_standard.py из /root/Claude/agents/video/reels_factory/; hardened-сервис получает тот же файл через read-only bind папки /var/lib/reels-hook-standard (так замена файла при синхронизации не оставляет сервис на старом inode), заданный в drop-in.
После установки: systemctl daemon-reload && systemctl restart smagin-mini. Проверить доступность master внутри namespace сервиса и параметры rules в hooks API.
Секреты остаются в /etc/smagin-mini/env; сюда их не копировать.

Очередь импорта принимает только прошедшие структурную проверку хуки. Готовая пачка дополнительно требует Critic-отчёт полной связки. Записи legacy участвуют только в дедупликации. Непрошедшие старые записи основной базы не входят в свободный запас и положительные примеры.
