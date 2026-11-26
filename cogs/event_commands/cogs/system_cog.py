import discord
from discord import app_commands
from discord.ext import commands

from utils.auth import is_admin, is_master, is_owner
from utils.config import config
from utils.i18n import load_guild_translations, t

from ..views.help import HelpView

SUFFIX = config.command_suffix


class SystemCommands(commands.Cog, name="SystemCommands"):
    """Bot-level command-tree synchronization and global help commands."""

    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="sync", aliases=["sync_nexus"])
    @commands.guild_only()
    async def sync_prefix(self, ctx: commands.Context, spec: str | None = None):
        if ctx.guild is None:
            return None
        if spec in ("global", "copy"):
            if not await is_owner(ctx):
                return await ctx.send(t("ERR_ADMIN_ONLY", guild_id=ctx.guild.id))
        else:
            if not (await is_master(ctx) or await is_admin(ctx)):
                return await ctx.send(t("ERR_ADMIN_ONLY", guild_id=ctx.guild.id))

        await ctx.send(t("SYNC_START", guild_id=ctx.guild.id))
        try:
            if spec == "global":
                synced = await self.bot.tree.sync()
                await ctx.send(t("SYNC_GLOBAL_OK", guild_id=ctx.guild.id).replace("{count}", str(len(synced))))
            elif spec == "copy":
                self.bot.tree.copy_global_to(guild=ctx.guild)
                synced = await self.bot.tree.sync(guild=ctx.guild)
                await ctx.send(t("SYNC_COPY_OK", guild_id=ctx.guild.id).replace("{count}", str(len(synced))))
            else:
                synced = await self.bot.tree.sync(guild=ctx.guild)
                await ctx.send(t("SYNC_GUILD_OK", guild_id=ctx.guild.id).replace("{count}", str(len(synced))))
        except Exception as e:
            await ctx.send(t("SYNC_FAILED", guild_id=ctx.guild.id).replace("{e}", str(e)))
        return None

    @commands.command(name="clear_commands", aliases=["clear_commands_nexus"])
    @commands.guild_only()
    async def clear_commands_prefix(self, ctx: commands.Context):
        if ctx.guild is None:
            return None
        # Destructive global action: strictly restricted to Bot Owner
        if not await is_owner(ctx):
            return await ctx.send(t("ERR_ADMIN_ONLY", guild_id=ctx.guild.id))

        await ctx.send(t("SYNC_CLEAR_START", guild_id=ctx.guild.id))
        try:
            self.bot.tree.clear_commands(guild=None)
            await self.bot.tree.sync(guild=None)
            self.bot.tree.clear_commands(guild=ctx.guild)
            await self.bot.tree.sync(guild=ctx.guild)
            await ctx.send(t("SYNC_CLEAR_SUCCESS", guild_id=ctx.guild.id).replace("{suffix}", SUFFIX))
        except Exception as e:
            await ctx.send(t("SYNC_FAILED", guild_id=ctx.guild.id).replace("{e}", str(e)))

    @app_commands.command(name="help", description="Show a guide to all bot commands and features")
    async def show_help(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await load_guild_translations(interaction.guild_id)

        view = HelpView(self.bot, interaction.guild_id)
        await view.build()
        await interaction.followup.send(view=view, ephemeral=True)

