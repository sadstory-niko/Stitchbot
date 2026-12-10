# Бот «схема для вышивки»

Telegram-бот: присылаете картинку, получаете схему для вышивки крестиком из ниток DMC или Гамма (выбор палитры в меню).

Что приходит в ответ:
- картинка «как будет выглядеть вышивка»;
- PNG-схема с символами, сеткой, жирными линиями через 10 клеток и нумерацией;
- PDF для печати: обзорная страница, листы схемы с линейками и метками стыковки, легенда
  с номерами ниток выбранной фирмы (DMC или Гамма), числом крестиков и расходом мотков;
- короткая легенда в сообщении и кнопки «больше/меньше цветов», «больше/меньше размер»,
  «другой режим», «изменить параметры»;
- по желанию файл проекта `.json`.

Параметры кнопками: ширина (30/50/80/100/150/своя), число цветов (8–48, своё, без
ограничения), дизеринг (выкл./Floyd–Steinberg/Atkinson), режим (фото/рисунок/пиксель-арт),
удаление фона, канва (11–28 ct), палитра ниток (DMC / Гамма, запоминается), поворот, а в «Ещё…» очистка шума, число нитей, вид PDF
(цвет+символы / только цвет / ч-б символы), бумага A4/Letter, сортировка легенды, файл проекта.

Команды: `/start`, `/help`, `/settings`, `/palette 310` (`/palette gamma 0001`), `/language`, `/cancel`,
`/privacy`, `/delete_my_data`.

## 1. Получить токен у BotFather

1. В Telegram откройте **@BotFather** (с синей галочкой).
2. Отправьте `/newbot`.
3. Введите имя бота (как его будут видеть люди), например «Схема для вышивки».
4. Введите username, он должен заканчиваться на `bot`, например `my_stitch_pattern_bot`.
5. BotFather пришлёт токен вида `123456789:AA...`. Это пароль от бота:
   не пересылайте его никому, не публикуйте и не коммитьте в git.
   Если токен утёк, в BotFather: `/mybots` → ваш бот → *API Token* → *Revoke*.
6. (Необязательно) `/setdescription` и `/setuserpic` для описания и аватарки.
   Список команд бот выставит сам при запуске.

## 2. Запуск на своём компьютере

Нужен Python 3.11 или новее.

```bash
cd stitchbot
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # Windows: copy .env.example .env
# откройте .env в редакторе и впишите BOT_TOKEN=ваш_токен

python main.py
```

Откройте своего бота в Telegram и отправьте ему картинку. Остановить бота: `Ctrl+C`.

HEIC (фото с iPhone): `pip install pillow-heif`. Деление огромных PDF на части:
`pip install pypdf` (обычно не нужно, PDF получаются небольшими).

## 3. Запуск в Docker

```bash
cp .env.example .env               # впишите BOT_TOKEN
docker compose up -d --build
docker compose logs -f             # логи
docker compose down                # остановить
```

Настройки пользователей лежат в томе `botdata` (SQLite), временные картинки в tmpfs.
Контейнер работает от обычного пользователя и перезапускается после сбоя
(`restart: unless-stopped`).

## 4. Переменные окружения

| Переменная | По умолчанию | Что делает |
|---|---|---|
| `BOT_TOKEN` | — | токен от BotFather (обязательно) |
| `MAX_WIDTH` | 400 | максимальная ширина и высота схемы, клеток |
| `MAX_FILE_MB` | 20 | максимальный размер входного файла (больше 20 Bot API не скачает) |
| `WORKERS` | ядер − 1 | сколько схем считается одновременно |
| `RATE_LIMIT_PER_MIN` | 5 | конвертаций в минуту на пользователя (предпросмотров втрое больше) |
| `TEMP_TTL_MIN` | 60 | через сколько минут бездействия удалять исходную картинку |
| `JOB_TIMEOUT_SEC` | 60 | таймаут одной конвертации |
| `MAX_QUEUE` | 50 | сколько задач может ждать в очереди |
| `LOG_LEVEL` | INFO | уровень логов (JSON в stdout) |
| `DATA_DIR` / `TEMP_DIR` | `var` / `var/tmp` | где база и временные файлы |
| `WEBHOOK_URL` | пусто | если задан, бот работает через webhook вместо long polling |
| `WEBHOOK_SECRET`, `WEBHOOK_HOST`, `WEBHOOK_PORT`, `WEBHOOK_PATH` | —, 0.0.0.0, 8080, /webhook | настройки webhook |

## 5. Как устроено

```
converter/   ядро без Telegram: загрузка, Lab/CIEDE2000, k-means, дизеринг, очистка, статистика
export/      PNG-схема, превью «вышивки», PDF, файл проекта .json
bot/         aiogram: команды, меню параметров, FSM, очередь задач, лимиты, middleware
storage/     SQLite с настройками, временные файлы с автоудалением
locales/     тексты ru/en
data/        палитры DMC и Гамма, символы, шрифты DejaVu (см. data/README.md)
tests/       pytest
docs/        DECISIONS.md: почему сделано так, а не иначе
```

Ядро можно использовать без бота:

```python
from converter import convert, Params
from export import build_pdf, render_chart, to_png_bytes

pattern = convert("cat.jpg", Params(width=120, max_colors=24))
open("cat.pdf", "wb").write(build_pdf(pattern))
open("cat.png", "wb").write(to_png_bytes(render_chart(pattern)))
```

Скорость: картинка 4000×3000 → схема 300×225 на 40 цветов считается примерно за 2,5 с на
одном ядре (есть тест).

## 6. Тесты и линтер

```bash
pip install -r requirements-dev.txt pypdf
pytest
ruff check . && ruff format --check .
```

## Данные о цветах

Палитра DMC взята из открытого набора `craft-color-codes` (CC BY 4.0, MakeBead),
подробности и TODO в [data/README.md](data/README.md). Русских названий цветов пока нет.
Палитра Гамма (598 цветов) собрана из таблицы соответствия Гамма → DMC с freehandmade.com:
номера, русские названия, цвет образца и близкий номер DMC с оценкой сходства. Цвета Гаммы
менее точные, чем DMC (официальных RGB нет), подробности в data/README.md.
Цвета на экране приблизительные: нитки покупайте по номеру.
