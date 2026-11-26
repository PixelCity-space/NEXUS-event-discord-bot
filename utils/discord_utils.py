import re

import discord

from utils.logger import log


async def resolve_channel(guild: discord.Guild | None, channel_query: str | int | None) -> int | None:
    """
    Tries to resolve a channel by ID, mention (<#ID>), or Name.
    Returns the integer channel_id or None if not found.
    """
    if not guild or not channel_query:
        return None

    query = str(channel_query).strip()

    # Extract ID from mention (<#123456789>) or strip leading #
    mention_match = re.match(r'^<#(\d+)>$', query)
    query = mention_match.group(1) if mention_match else query.lstrip('#').strip()

    # Try numeric ID lookup
    if query.isdigit():
        chan = guild.get_channel(int(query))
        if chan:
            return chan.id

    # Try matching by name
    for chan in guild.channels:
        if chan.name == query:
            return chan.id

    return None

def resolve_role(guild: discord.Guild | None, role_query: str | int | None) -> discord.Role | None:
    """
    Tries to resolve a role by ID, mention (<@&ID>), or Name.
    Returns the discord.Role object or None if not found.
    """
    if not guild or not role_query:
        return None

    query = str(role_query).strip()

    mention_match = re.match(r'^<@&(\d+)>$', query)
    query = mention_match.group(1) if mention_match else query.lstrip('@').strip()

    if query.isdigit():
        role = guild.get_role(int(query))
        if role:
            return role

    for role in guild.roles:
        if role.name == query:
            return role

    return None

async def resolve_user(bot: discord.Client, user_id: str | int | None) -> discord.User | discord.Member | None:
    """
    Safely resolves a Discord user or member from cache or API fetch.
    Returns discord.User/Member or None.
    """
    if not user_id:
        return None

    try:
        uid = int(str(user_id).strip().strip('<@!>&'))
        user = bot.get_user(uid)
        if user:
            return user
        return await bot.fetch_user(uid)
    except Exception as e:
        log.debug("[DiscordUtils] Could not resolve user %s: %s", user_id, e)
        return None
