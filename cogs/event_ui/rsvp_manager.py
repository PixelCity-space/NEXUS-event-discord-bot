import contextlib

import discord

import database
from services.discord_resource_service import (
    assign_temp_role_to_user,
    sync_member_temp_role,
)
from services.rsvp_service import (
    RSVP_COOLDOWN_SECONDS,
    _rsvp_cooldowns,
    execute_rsvp_change,
    execute_waitlist_promotion,
    validate_rsvp_eligibility,
)
from utils.emoji_utils import resolve_placeholders
from utils.extra_data import parse_extra_data
from utils.i18n import t
from utils.logger import log

from .config import get_event_conf
from .lobby import process_lobby_transition
from .notifications import notify_promotion

__all__ = [
    "RSVP_COOLDOWN_SECONDS",
    "_rsvp_cooldowns",
    "handle_rsvp",
    "try_promote_waiting",
]


async def _refresh_rsvp_view(
    view,
    bot: discord.Client,
    event_id: str,
    interaction: discord.Interaction,
    db_event: dict | None = None,
    rsvps: list | None = None,
) -> None:
    """Rebuilds and refreshes the Discord event card message after an RSVP change."""
    try:
        new_view = view.__class__(bot, event_id, view.event_conf)
        await new_view.prepare(db_event=db_event, rsvps=rsvps)

        if not interaction.response.is_done():
            await interaction.response.edit_message(content=None, embeds=[], view=new_view)
        else:
            await interaction.edit_original_response(content=None, embeds=[], view=new_view)
    except Exception as e:
        log.debug(f"Refresh handling error: {e}")
        with contextlib.suppress(Exception):
            await interaction.edit_original_response(view=view)


async def try_promote_waiting(
    bot,
    event_id: str,
    event_conf: dict,
    active_set: dict,
    interaction: discord.Interaction,
    db_event: dict,
    role_limits: dict,
    rsvps=None,
):
    """Attempts to promote eligible waiting users atomically, notifies them, and syncs temp roles."""
    promoted_users = await execute_waitlist_promotion(
        event_id=event_id,
        event_conf=event_conf,
        active_set=active_set,
        role_limits=role_limits,
    )

    for promoted_uid, promoted_role in promoted_users:
        opt = next((o for o in active_set["options"] if o["id"] == promoted_role), None)
        if opt:
            try:
                await notify_promotion(
                    bot, interaction, event_id, event_conf, promoted_uid, opt, db_event=db_event
                )
            except Exception as e:
                log.error(f"[RSVP] Failed to send promotion notification to {promoted_uid}: {e}")

        log.info(f"[Promotion] User {promoted_uid} promoted to {promoted_role} for event {event_id}")

        if rsvps is not None:
            for r in rsvps:
                if r["user_id"] == promoted_uid:
                    r["status"] = promoted_role
                    break

        if db_event.get("use_temp_role") and db_event.get("temp_role_id") and interaction.guild:
            await assign_temp_role_to_user(
                guild=interaction.guild,
                user_id=promoted_uid,
                temp_role_id=db_event["temp_role_id"],
                event_id=event_id,
                reason=f"RSVP Auto-Promoted: {event_id}",
            )


async def handle_rsvp(view, interaction: discord.Interaction, status: str):
    """Processes user RSVP click, delegating domain rules to rsvp_service and updating Discord state."""
    event_id = view.event_id
    bot = view.bot
    active_set = view.active_set

    db_event = await database.get_active_event(event_id)
    if not db_event:
        await interaction.response.send_message(t("ERR_EV_NOT_FOUND"), ephemeral=True)
        return

    is_member = isinstance(interaction.user, discord.Member)
    member_role_ids = {str(r.id) for r in getattr(interaction.user, "roles", [])} if is_member else set()

    rejection = validate_rsvp_eligibility(
        db_event=db_event,
        user_id=interaction.user.id,
        guild_id=interaction.guild_id,
        is_member=is_member,
        member_role_ids=member_role_ids,
    )
    if rejection:
        err_key, err_kwargs = rejection
        await interaction.response.send_message(t(err_key, **err_kwargs), ephemeral=True)
        return

    extra_dto = parse_extra_data(db_event.get("extra_data"))
    if not view.event_conf:
        view.event_conf = get_event_conf(str(db_event.get("config_name") or ""))
        if not view.event_conf:
            view.event_conf = dict(db_event)
            view.event_conf.update(extra_dto.to_dict())

    outcome = await execute_rsvp_change(
        event_id=event_id,
        user_id=interaction.user.id,
        status=status,
        db_event=db_event,
        event_conf=view.event_conf,
        active_set=active_set,
        guild_id=interaction.guild_id,
    )

    if not outcome.allowed:
        await interaction.response.send_message(
            t(outcome.error_key or "ERR_WIZARD_GENERAL", **(outcome.error_kwargs or {})),
            ephemeral=True,
        )
        return

    opt = next((o for o in active_set["options"] if o["id"] == status), None)
    if outcome.is_waitlist:
        try:
            role_lbl = (opt.get("label") or status) if opt else status
            hint = t("MSG_WAITLIST_HINT", guild_id=interaction.guild_id, user_id=interaction.user.id, role=role_lbl)
            await interaction.user.send(resolve_placeholders(hint))
        except Exception as e:
            log.debug("waitlist hint DM: %s", e)

    await interaction.response.defer()

    # Sync temporary Discord role
    await sync_member_temp_role(
        guild=interaction.guild,
        member=interaction.user,
        temp_role_id=db_event.get("temp_role_id"),
        should_have=outcome.is_positive_now,
        event_id=event_id,
    )

    # Promote queued users if a positive slot was vacated
    if outcome.should_promote:
        await try_promote_waiting(
            bot,
            event_id,
            view.event_conf,
            active_set,
            interaction,
            db_event,
            outcome.role_limits or {},
            rsvps=outcome.rsvps,
        )

    gid_raw = interaction.guild_id or db_event.get("guild_id")
    if db_event.get("lobby_mode") and gid_raw:
        updated_ev = await process_lobby_transition(
            bot,
            event_id,
            active_set,
            int(str(gid_raw)),
            db_event=db_event,
            rsvps=outcome.rsvps,
        )
        if updated_ev is not None:
            db_event = updated_ev

    await _refresh_rsvp_view(
        view, bot, event_id, interaction, db_event=db_event, rsvps=outcome.rsvps
    )
    log.info(f"User {interaction.user} RSVP'd {status} for event {event_id}", guild_id=interaction.guild_id)
