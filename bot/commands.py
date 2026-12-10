"""Slash commands: /start /help /privacy /cancel /language /settings /palette /delete_my_data."""

from __future__ import annotations

import html

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from converter import PALETTES, brand_name, get_palette, palette_id
from export import swatch
from locales import t
from storage.db import UserSettings

from . import menu
from .context import App

router = Router(name="commands")


@router.message(CommandStart())
async def cmd_start(message: Message, lang: str) -> None:
    await message.answer(t(lang, "start"))


@router.message(Command("help"))
async def cmd_help(message: Message, lang: str, app: App) -> None:
    await message.answer(
        t(lang, "help", max_mb=app.settings.max_file_mb, max_w=app.settings.max_width)
    )


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, lang: str, app: App) -> None:
    await message.answer(t(lang, "privacy", ttl=app.settings.temp_ttl_min))


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, lang: str, app: App) -> None:
    await state.clear()
    app.temp.clear_user(message.from_user.id)
    await message.answer(t(lang, "cancelled"))


@router.message(Command("language"))
async def cmd_language(message: Message, lang: str) -> None:
    await message.answer(t(lang, "choose_language"), reply_markup=menu.language_menu())


@router.callback_query(F.data.startswith("lang|"))
async def cb_language(cb: CallbackQuery, app: App, user_settings: UserSettings) -> None:
    new = cb.data.split("|", 1)[1]
    if new not in ("ru", "en"):
        await cb.answer()
        return
    user_settings.lang = new
    await app.repo.save(user_settings)
    await cb.message.edit_text(t(new, "language_set"))
    await cb.answer()


@router.message(Command("settings"))
async def cmd_settings(message: Message, lang: str, user_settings: UserSettings) -> None:
    params, output = menu.default_state(user_settings.params, user_settings.output)
    await message.answer(
        t(lang, "settings_title") + "\n\n" + menu.summary(lang, params, output),
        reply_markup=menu.main_menu(lang, "d", params, output),
    )


_EXAMPLES = {"dmc": "310", "gamma": "0001"}


@router.message(Command("palette"))
async def cmd_palette(
    message: Message, command: CommandObject, lang: str, user_settings: UserSettings
) -> None:
    """``/palette`` info, ``/palette 310`` in the user's palette, ``/palette gamma 0001``."""
    pid = palette_id((user_settings.params or {}).get("palette"))
    words = (command.args or "").split()
    if words and words[0].lower() in PALETTES:
        pid = words.pop(0).lower()
    pal, brand, example = get_palette(pid), brand_name(pid), _EXAMPLES[pid]
    if not words:
        text = t(lang, "palette_info", brand=brand, n=len(pal), example=example)
        if pid != "dmc":
            text += "\n\n" + t(lang, "palette_gamma_note")
        await message.answer(text)
        return
    code = words[0]
    i = pal.find(code)
    if i is None:
        await message.answer(
            t(lang, "palette_not_found", brand=brand, code=html.escape(code[:20]), example=example)
        )
        return
    th = pal.threads[i]
    caption = t(
        lang,
        "palette_color",
        brand=brand,
        code=html.escape(th.code),
        name=html.escape(th.name(lang)),
        hex=th.hex,
        rgb=", ".join(map(str, th.rgb)),
    )
    if th.dmc:
        caption += "\n" + t(lang, "palette_dmc_analog", dmc=html.escape(th.dmc))
    await message.answer_photo(
        BufferedInputFile(swatch(th.rgb), f"{pid}_{th.code}.png"), caption=caption
    )


@router.message(Command("delete_my_data"))
async def cmd_delete(message: Message, state: FSMContext, lang: str, app: App) -> None:
    await state.clear()
    app.temp.clear_user(message.from_user.id)
    await app.repo.delete(message.from_user.id)
    await message.answer(t(lang, "data_deleted"))
