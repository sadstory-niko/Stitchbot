"""Main scenario: receive a picture, choose parameters, convert, send results."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InputMediaDocument,
    Message,
)
from aiogram.utils.chat_action import ChatActionSender

from converter import ImageLoadError, probe_image
from locales import t
from storage.db import UserSettings

from . import menu
from .context import App, Flow
from .jobs import JobResult, QueueFull, RateLimited, run_conversion

router = Router(name="flow")
log = logging.getLogger(__name__)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"}


# ---------------------------------------------------------------- receiving a picture


def _document_ok(message: Message) -> bool:
    doc = message.document
    mime = (doc.mime_type or "").lower()
    ext = Path(doc.file_name or "").suffix.lower()
    return mime.startswith("image/") or ext in IMAGE_EXTS


@router.message(F.photo | F.document)
async def on_image(
    message: Message,
    bot: Bot,
    state: FSMContext,
    lang: str,
    app: App,
    user_settings: UserSettings,
) -> None:
    uid = message.from_user.id
    if message.document and not _document_ok(message):
        await message.answer(t(lang, "err_format_doc"))
        return
    if message.photo:
        file = message.photo[-1]
        suffix = ".jpg"
    else:
        file = message.document
        suffix = Path(message.document.file_name or "").suffix.lower()[:6]
    limit = app.settings.max_file_mb * 1024 * 1024
    if file.file_size and file.file_size > limit:  # check before downloading
        await message.answer(t(lang, "err_file_too_big", max_mb=app.settings.max_file_mb))
        return

    path = app.temp.new_source_path(uid, suffix)  # replaces any previous session
    await state.clear()
    try:
        await bot.download(file.file_id, destination=path)
        w, h, _ = await asyncio.to_thread(probe_image, path)
    except ImageLoadError as e:
        app.temp.clear_user(uid)
        await message.answer(t(lang, e.code, **e.details))
        return
    except Exception:
        log.exception("download failed", extra={"user_id": uid})
        app.temp.clear_user(uid)
        await message.answer(t(lang, "err_download"))
        return

    params, output = menu.default_state(user_settings.params, user_settings.output)
    params["width"] = min(params["width"], app.settings.max_width)
    params["max_side"] = app.settings.max_width
    await state.set_state(Flow.choosing)
    await state.update_data(src=str(path), params=params, output=output)
    text = t(lang, "got_image", w=w, h=h)
    if message.photo:
        text += "\n\n" + t(lang, "hint_send_as_file")
    await message.answer(
        text + "\n\n" + menu.summary(lang, params, output),
        reply_markup=menu.main_menu(lang, "s", params, output),
    )


# ---------------------------------------------------------------- parameter menu


async def _state_for(ctx: str, state: FSMContext, user_settings: UserSettings) -> tuple[dict, dict]:
    if ctx == "d":
        return menu.default_state(user_settings.params, user_settings.output)
    data = await state.get_data()
    return data["params"], data["output"]


async def _store(ctx: str, state: FSMContext, app: App, us: UserSettings, params, output) -> None:
    if ctx == "d":
        us.params = {k: v for k, v in params.items() if k not in ("max_side", "seed")}
        us.output = output
        await app.repo.save(us)
    else:
        await state.update_data(params=params, output=output)


@router.callback_query(F.data.regexp(r"^[sd]\|"))
async def on_menu(
    cb: CallbackQuery,
    bot: Bot,
    state: FSMContext,
    lang: str,
    app: App,
    user_settings: UserSettings,
) -> None:
    ctx, cmd, arg = (cb.data.split("|") + ["", ""])[:3]
    if ctx == "s" and "src" not in await state.get_data():
        await cb.answer(t(lang, "err_no_image"), show_alert=True)
        return
    params, output = await _state_for(ctx, state, user_settings)
    header = t(lang, "settings_title") if ctx == "d" else t(lang, "params_title")

    if cmd in ("go", "pv"):
        await cb.answer()
        await convert_and_send(
            cb.message, bot, state, lang, app, cb.from_user.id, preview=cmd == "pv"
        )
        return
    if cmd == "close":
        await cb.message.edit_text(
            t(lang, "settings_saved") + "\n\n" + menu.summary(lang, params, output)
        )
        await cb.answer()
        return
    if cmd == "custom":
        await state.update_data(custom_field=arg, custom_ctx=ctx)
        if ctx == "d":
            await state.update_data(params=params, output=output)
        await state.set_state(Flow.custom_input)
        key = "ask_width" if arg == "width" else "ask_colors"
        await cb.message.answer(t(lang, key, max_w=app.settings.max_width))
        await cb.answer()
        return

    markup = None
    if cmd == "sub":
        markup = menu.submenu(lang, ctx, arg, params, output)
    elif cmd == "m":
        markup = menu.main_menu(lang, ctx, params, output)
    elif menu.apply(params, output, cmd, arg, app.settings.max_width):
        await _store(ctx, state, app, user_settings, params, output)
        if ctx == "s" and arg.startswith("palette="):
            # The thread brand is what the user owns: remember it for next pictures too.
            user_settings.params = {**user_settings.params, "palette": params["palette"]}
            await app.repo.save(user_settings)
        # Cycles/toggles stay in their submenu; picking a value returns to the main menu.
        in_more = (cmd == "cyc" and arg != "rotate") or (cmd == "tog" and arg == "json")
        markup = (
            menu.submenu(lang, ctx, "more", params, output)
            if in_more
            else menu.main_menu(lang, ctx, params, output)
        )
    if markup is not None:
        try:
            await cb.message.edit_text(
                header + "\n\n" + menu.summary(lang, params, output), reply_markup=markup
            )
        except Exception:  # "message is not modified" and similar
            pass
    await cb.answer()


@router.message(Flow.custom_input, F.text)
async def on_custom_value(
    message: Message, state: FSMContext, lang: str, app: App, user_settings: UserSettings
) -> None:
    data = await state.get_data()
    field, ctx = data.get("custom_field"), data.get("custom_ctx", "s")
    value = menu.parse_custom(field, message.text, app.settings.max_width)
    if value is None:  # keep the state and ask again
        lo_hi = f"10–{app.settings.max_width}" if field == "width" else "2–120"
        await message.answer(t(lang, "err_bad_number", range=lo_hi))
        return
    params, output = data["params"], data["output"]
    params["width" if field == "width" else "max_colors"] = value
    await _store(ctx, state, app, user_settings, params, output)
    await state.set_state(Flow.choosing if "src" in data else None)
    header = t(lang, "settings_title") if ctx == "d" else t(lang, "params_title")
    await message.answer(
        header + "\n\n" + menu.summary(lang, params, output),
        reply_markup=menu.main_menu(lang, ctx, params, output),
    )


# ---------------------------------------------------------------- result buttons


@router.callback_query(F.data.startswith("r|"))
async def on_result_button(
    cb: CallbackQuery, bot: Bot, state: FSMContext, lang: str, app: App
) -> None:
    _, what, arg = (cb.data.split("|") + ["", ""])[:3]
    data = await state.get_data()
    if "src" not in data:
        await cb.answer(t(lang, "err_no_image"), show_alert=True)
        return
    params, output = data["params"], data["output"]
    if what == "edit":
        await state.set_state(Flow.choosing)
        await cb.message.answer(
            t(lang, "params_title") + "\n\n" + menu.summary(lang, params, output),
            reply_markup=menu.main_menu(lang, "s", params, output),
        )
        await cb.answer()
        return
    if not menu.step(params, what, int(arg or 1), app.settings.max_width):
        await cb.answer(t(lang, "limit_reached"), show_alert=False)
        return
    await state.update_data(params=params)
    await cb.answer(menu.summary(lang, params, output).replace("<b>", "").replace("</b>", "")[:190])
    await convert_and_send(cb.message, bot, state, lang, app, cb.from_user.id, preview=False)


@router.message(F.text & ~F.text.startswith("/"))
async def on_other_text(message: Message, lang: str) -> None:
    await message.answer(t(lang, "send_image"))


# ---------------------------------------------------------------- conversion


async def convert_and_send(
    message: Message, bot: Bot, state: FSMContext, lang: str, app: App, uid: int, preview: bool
) -> None:
    chat_id = message.chat.id
    data = await state.get_data()
    src = Path(data["src"])
    if not app.temp.touch(src):
        await state.clear()
        await bot.send_message(chat_id, t(lang, "err_expired"))
        return
    if uid in app.active_users:
        await bot.send_message(chat_id, t(lang, "err_busy"))
        return
    try:
        (app.preview_limiter if preview else app.limiter).check(uid)
    except RateLimited as e:
        await bot.send_message(chat_id, t(lang, "err_rate_limit", sec=e.retry_in))
        return

    app.active_users.add(uid)
    status = await bot.send_message(chat_id, t(lang, "processing"))

    async def on_queued(pos: int) -> None:
        await status.edit_text(t(lang, "queued", pos=pos))

    try:
        action = "upload_photo" if preview else "upload_document"
        async with ChatActionSender(bot=bot, chat_id=chat_id, action=action):
            result: JobResult = await app.jobs.submit(
                run_conversion,
                str(src),
                data["params"],
                data["output"],
                lang,
                preview,
                on_queued=on_queued,
            )
            await _send_result(bot, chat_id, lang, result, preview, data["params"], data["output"])
    except QueueFull:
        await bot.send_message(chat_id, t(lang, "err_overloaded"))
    except TimeoutError:
        log.warning("job timeout", extra={"user_id": uid})
        await bot.send_message(chat_id, t(lang, "err_timeout", sec=app.settings.job_timeout_sec))
    except ImageLoadError as e:
        await bot.send_message(chat_id, t(lang, e.code, **e.details))
    except Exception:
        log.exception("conversion failed", extra={"user_id": uid})
        await bot.send_message(chat_id, t(lang, "err_internal"))
    finally:
        app.active_users.discard(uid)
        try:
            await status.delete()
        except Exception:
            pass


async def _send_result(
    bot: Bot, chat_id: int, lang: str, r: JobResult, preview: bool, params: dict, output: dict
) -> None:
    name = f"pattern_{r.width}x{r.height}_{r.colors}c"
    if preview:
        await bot.send_photo(
            chat_id,
            BufferedInputFile(r.stitched_jpg, f"{name}_preview.jpg"),
            caption=t(lang, "preview_caption", w=r.width, h=r.height, n=r.colors),
            reply_markup=menu.main_menu(lang, "s", params, output),
        )
        return
    await bot.send_photo(
        chat_id,
        BufferedInputFile(r.stitched_jpg, f"{name}_look.jpg"),
        caption=t(lang, "look_caption"),
    )
    docs = [BufferedInputFile(r.chart_png or b"", f"{name}.png")]
    parts = r.pdf_parts or []
    for i, part in enumerate(parts, 1):
        suffix = f"_part{i}" if len(parts) > 1 else ""
        docs.append(BufferedInputFile(part, f"{name}{suffix}.pdf"))
    if r.project_json:
        docs.append(BufferedInputFile(r.project_json, f"{name}.json"))
    for i in range(0, len(docs), 10):  # media groups hold up to 10 files
        group = docs[i : i + 10]
        if len(group) == 1:
            await bot.send_document(chat_id, group[0])
        else:
            await bot.send_media_group(chat_id, [InputMediaDocument(media=d) for d in group])
    text = r.legend
    if len(parts) > 1:
        text += "\n\n" + t(lang, "pdf_split_note", n=len(parts))
    await bot.send_message(chat_id, text, reply_markup=menu.result_menu(lang))
