"""Bot logic with mocked Telegram objects (no network)."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from bot import commands, flow, menu
from bot.context import App, Flow
from bot.jobs import JobQueue, QueueFull, RateLimited, RateLimiter
from config import Settings
from storage.db import SettingsRepo, UserSettings
from storage.tempfiles import TempStore

from .conftest import png_bytes

# ---------------------------------------------------------------- pure menu logic


def test_menu_apply_and_steps():
    params, output = menu.default_state({}, {})
    assert params["width"] == 100 and params["max_colors"] == 32
    assert menu.apply(params, output, "set", "width=50")
    assert params["width"] == 50
    assert menu.apply(params, output, "set", "max_colors=none")
    assert params["max_colors"] is None
    assert menu.apply(params, output, "tog", "remove_bg") and params["remove_bg"]
    assert menu.apply(params, output, "cyc", "pdf_mode") and output["pdf_mode"] == "color"
    assert not menu.apply(params, output, "set", "dither=bogus")
    assert menu.step(params, "colors", -1) and params["max_colors"] == 120
    assert menu.step(params, "size", 1) and params["width"] == 80
    params["width"] = 400
    assert not menu.step(params, "size", 1)
    assert menu.step(params, "mode", 1) and params["mode"] == "drawing"


@pytest.mark.parametrize(
    ("field", "text", "expected"),
    [
        ("width", "120", 120),
        ("width", "5", None),
        ("width", "abc", None),
        ("max_colors", "2", 2),
        ("max_colors", "121", None),
    ],
)
def test_parse_custom(field, text, expected):
    assert menu.parse_custom(field, text) == expected


def test_keyboards_callback_data_fit_limit():
    params, output = menu.default_state({}, {})
    kbs = [menu.main_menu("ru", "s", params, output), menu.result_menu("en")]
    kbs += [
        menu.submenu("ru", "d", n, params, output)
        for n in ("width", "colors", "dither", "mode", "fabric", "palette", "more")
    ]
    for kb in kbs:
        for row in kb.inline_keyboard:
            for b in row:
                assert len(b.callback_data.encode()) <= 64


# ---------------------------------------------------------------- limits and queue


def test_rate_limiter():
    rl = RateLimiter(2, window=60)
    rl.check(1, now=0)
    rl.check(1, now=1)
    with pytest.raises(RateLimited) as e:
        rl.check(1, now=2)
    assert 0 < e.value.retry_in <= 60
    rl.check(2, now=2)  # other users unaffected
    rl.check(1, now=61)  # window passed


def _slow(x):
    import time

    time.sleep(0.2)
    return x * 2


async def test_job_queue_parallelism_positions_and_overflow():
    q = JobQueue(workers=2, timeout=5, max_queue=2, executor=ThreadPoolExecutor(4))
    positions = []
    tasks = [asyncio.create_task(q.submit(_slow, i, on_queued=positions.append)) for i in range(4)]
    await asyncio.sleep(0.05)
    with pytest.raises(QueueFull):
        await q.submit(_slow, 99)
    assert sorted(await asyncio.gather(*tasks)) == [0, 2, 4, 6]
    assert positions == [1, 2]  # two jobs had to wait
    q.shutdown()


async def test_job_queue_timeout():
    q = JobQueue(workers=1, timeout=0.05, executor=ThreadPoolExecutor(1))
    with pytest.raises(TimeoutError):
        await q.submit(_slow, 1)
    q.shutdown()


# ---------------------------------------------------------------- handlers


@pytest.fixture
async def app(tmp_path):
    settings = Settings(bot_token="test", data_dir=tmp_path, temp_dir=tmp_path / "tmp", workers=1)
    repo = SettingsRepo(":memory:")
    await repo.open()
    a = App(
        settings=settings,
        repo=repo,
        temp=TempStore(settings.temp_dir),
        jobs=JobQueue(1, 30, executor=ThreadPoolExecutor(1)),
        limiter=RateLimiter(5),
        preview_limiter=RateLimiter(15),
    )
    yield a
    a.jobs.shutdown()
    await repo.close()


@pytest.fixture
def state():
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=10, user_id=10))


def make_message(**kw):
    m = MagicMock()
    m.from_user = SimpleNamespace(id=10, language_code="ru")
    m.chat = SimpleNamespace(id=10)
    m.answer = AsyncMock()
    m.answer_photo = AsyncMock()
    m.photo = None
    m.document = None
    for k, v in kw.items():
        setattr(m, k, v)
    return m


def make_bot(image_bytes: bytes = b""):
    bot = MagicMock()

    async def download(file_id, destination):
        Path(destination).write_bytes(image_bytes)

    bot.download = AsyncMock(side_effect=download)
    status = MagicMock(edit_text=AsyncMock(), delete=AsyncMock())
    bot.send_message = AsyncMock(return_value=status)
    bot.send_photo = AsyncMock()
    bot.send_document = AsyncMock()
    bot.send_media_group = AsyncMock()
    bot.send_chat_action = AsyncMock()
    return bot


async def test_start_and_help(app):
    m = make_message()
    await commands.cmd_start(m, lang="ru")
    assert "картинк" in m.answer.call_args.args[0]
    m = make_message()
    await commands.cmd_help(m, lang="en", app=app)
    assert "Width" in m.answer.call_args.args[0]


async def test_main_scenario(app, state, photo):
    doc = SimpleNamespace(file_id="f1", file_size=1000, mime_type="image/png", file_name="a.png")
    m = make_message(document=doc)
    bot = make_bot(png_bytes(photo))
    await flow.on_image(m, bot, state, "ru", app, UserSettings(10))
    assert await state.get_state() == Flow.choosing
    data = await state.get_data()
    assert Path(data["src"]).exists()
    assert m.answer.call_args.kwargs["reply_markup"] is not None

    data["params"]["width"] = 40
    await state.update_data(params=data["params"])
    await flow.convert_and_send(m, bot, state, "ru", app, uid=10, preview=False)
    bot.send_photo.assert_awaited()  # stitched preview
    files = [d.media.filename for d in bot.send_media_group.call_args.args[1]]
    assert any(f.endswith(".png") for f in files) and any(f.endswith(".pdf") for f in files)
    legend = bot.send_message.call_args_list[-1]
    assert "DMC" in legend.args[1]

    # Same picture with the Gamma palette: legend uses Gamma numbers.
    data = await state.get_data()
    data["params"]["palette"] = "gamma"
    await state.update_data(params=data["params"])
    await flow.convert_and_send(m, bot, state, "ru", app, uid=10, preview=False)
    legend = bot.send_message.call_args_list[-1].args[1]
    assert "Gamma" in legend and "≈ DMC" in legend

    # Re-conversion with "more colours" reuses the same source picture.
    cb = MagicMock(
        data="r|colors|1", from_user=SimpleNamespace(id=10), message=m, answer=AsyncMock()
    )
    await flow.on_result_button(cb, bot, state, "ru", app)
    assert (await state.get_data())["params"]["max_colors"] == 40
    assert bot.send_media_group.await_count == 3  # DMC, Gamma, then "more colours"


async def test_file_too_big_rejected_before_download(app, state):
    doc = SimpleNamespace(
        file_id="f", file_size=50 * 1024 * 1024, mime_type="image/jpeg", file_name="big.jpg"
    )
    m = make_message(document=doc)
    bot = make_bot()
    await flow.on_image(m, bot, state, "en", app, UserSettings(10))
    bot.download.assert_not_called()
    assert "20 MB" in m.answer.call_args.args[0]


async def test_not_an_image(app, state):
    doc = SimpleNamespace(file_id="f", file_size=10, mime_type="application/pdf", file_name="x.pdf")
    m = make_message(document=doc)
    await flow.on_image(m, make_bot(), state, "en", app, UserSettings(10))
    assert "image" in m.answer.call_args.args[0]


async def test_broken_image(app, state):
    doc = SimpleNamespace(file_id="f", file_size=10, mime_type="image/png", file_name="x.png")
    m = make_message(document=doc)
    await flow.on_image(m, make_bot(b"garbage"), state, "en", app, UserSettings(10))
    assert "read" in m.answer.call_args.args[0]
    assert await state.get_state() is None


async def test_custom_input_bad_then_good(app, state):
    await state.set_state(Flow.custom_input)
    params, output = menu.default_state({}, {})
    await state.update_data(
        src="x", params=params, output=output, custom_field="width", custom_ctx="s"
    )
    m = make_message(text="lots")
    await flow.on_custom_value(m, state, "en", app, UserSettings(10))
    assert await state.get_state() == Flow.custom_input  # asked again, state kept
    m = make_message(text="77")
    await flow.on_custom_value(m, state, "en", app, UserSettings(10))
    assert (await state.get_data())["params"]["width"] == 77
    assert await state.get_state() == Flow.choosing


async def test_cancel_clears_files(app, state):
    p = app.temp.new_source_path(10, ".png")
    p.write_bytes(b"x")
    await state.set_state(Flow.choosing)
    m = make_message()
    await commands.cmd_cancel(m, state, "ru", app)
    assert not p.exists() and await state.get_state() is None


async def test_rate_limit_message(app, state, photo):
    p = app.temp.new_source_path(10, ".png")
    p.write_bytes(png_bytes(photo))
    params, output = menu.default_state({"width": 20}, {})
    await state.update_data(src=str(p), params=params, output=output)
    app.limiter = RateLimiter(1)
    bot = make_bot()
    m = make_message()
    await flow.convert_and_send(m, bot, state, "en", app, 10, preview=True)
    await flow.convert_and_send(m, bot, state, "en", app, 10, preview=False)
    await flow.convert_and_send(m, bot, state, "en", app, 10, preview=False)
    assert "Too many requests" in bot.send_message.call_args.args[1]


async def test_palette_lookup():
    m = make_message()
    await commands.cmd_palette(m, SimpleNamespace(args="310"), "ru", UserSettings(10))
    assert "DMC 310" in m.answer_photo.call_args.kwargs["caption"]
    m = make_message()
    await commands.cmd_palette(m, SimpleNamespace(args="<b>"), "ru", UserSettings(10))
    assert "&lt;b&gt;" in m.answer.call_args.args[0]


async def test_palette_lookup_gamma():
    gamma_user = UserSettings(10, params={"palette": "gamma"})
    m = make_message()
    await commands.cmd_palette(m, SimpleNamespace(args="1"), "ru", gamma_user)
    caption = m.answer_photo.call_args.kwargs["caption"]
    assert "Gamma 0001" in caption and "Кремовый" in caption and "DMC" in caption
    m = make_message()
    await commands.cmd_palette(m, SimpleNamespace(args="dmc 310"), "en", gamma_user)
    assert "DMC 310" in m.answer_photo.call_args.kwargs["caption"]
    m = make_message()
    await commands.cmd_palette(m, SimpleNamespace(args=None), "ru", gamma_user)
    assert "Gamma" in m.answer.call_args.args[0] and "598" in m.answer.call_args.args[0]


def test_menu_palette_choice():
    params, output = menu.default_state({}, {})
    assert params["palette"] == "dmc"
    assert menu.apply(params, output, "set", "palette=gamma") and params["palette"] == "gamma"
    assert not menu.apply(params, output, "set", "palette=anchor")
    assert "Гамма" in menu.summary("ru", params, output)
    kb = menu.submenu("ru", "s", "palette", params, output)
    labels = [b.text for row in kb.inline_keyboard for b in row]
    assert "✓ Гамма" in labels and "DMC" in labels
    # Old saved settings without a palette, or with a broken one, fall back to DMC.
    assert menu.default_state({"palette": "xyz"}, {})[0]["palette"] == "dmc"


async def test_palette_choice_is_remembered(app, state):
    params, output = menu.default_state({}, {})
    await state.set_state(Flow.choosing)
    await state.update_data(src="x", params=params, output=output)
    us = UserSettings(10)
    m = make_message()
    m.edit_text = AsyncMock()
    cb = MagicMock(data="s|set|palette=gamma", message=m, answer=AsyncMock())
    await flow.on_menu(cb, make_bot(), state, "ru", app, us)
    assert (await state.get_data())["params"]["palette"] == "gamma"
    assert (await app.repo.get(10)).params["palette"] == "gamma"
    # Next picture starts with Gamma.
    assert menu.default_state(us.params, us.output)[0]["palette"] == "gamma"
