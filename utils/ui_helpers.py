"""Discord UI component factory helpers."""

from __future__ import annotations

import discord

from utils.emoji_utils import split_emoji


def make_select_option(label: str, **kwargs) -> discord.SelectOption:
    """Create a discord.SelectOption, auto-extracting any leading custom or unicode
    emoji from *label* into the separate ``emoji`` kwarg so Discord renders it
    properly (SelectOption.label is plain-text only).
    """
    explicit_emoji = kwargs.pop("emoji", None)
    extracted_emoji, clean_label = split_emoji(label)
    final_emoji = explicit_emoji or extracted_emoji
    if explicit_emoji is not None:
        clean_label = str(label) if label is not None else ""
    return discord.SelectOption(label=clean_label[:100], emoji=final_emoji, **kwargs)


def make_button(label: str | None, **kwargs) -> discord.ui.Button:
    """Create a discord.ui.Button, auto-extracting any leading custom or standard
    emoji from *label* into the separate ``emoji`` kwarg so Discord renders it
    properly (Button.label is plain-text only).
    """
    label_str = str(label) if label is not None else ""
    emoji_obj, clean_label = split_emoji(label_str)

    # If explicitly provided an emoji, let it override the extracted one
    final_emoji = kwargs.pop("emoji", emoji_obj)
    return discord.ui.Button(label=clean_label[:80], emoji=final_emoji, **kwargs)

