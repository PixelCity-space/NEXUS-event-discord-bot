import datetime
import random
import time

import discord
from discord import MediaGalleryItem

from services.discord_resource_service import iter_view_buttons
from utils.calendar_utils import (
    get_google_calendar_url,
    get_outlook_calendar_url,
    get_yahoo_calendar_url,
)
from utils.emoji_utils import make_button, to_emoji
from utils.emojis import COUNTDOWN, WARNING
from utils.enums import EventStatus
from utils.extra_data import parse_extra_data
from utils.i18n import t

from .participant_formatter import ParticipantFormatter, ParticipantRosterData


def _format_start_end_lines(start_ts: int, end_ts_raw: float | int | str | None, guild_id: int | None) -> str:
    """Formats start/end timestamp display lines (collapsing end time when on the same calendar date)."""
    line = f"**{t('EMBED_START_TIME', guild_id=guild_id)}:** <t:{start_ts}:F>"
    if end_ts_raw and int(float(end_ts_raw)) != start_ts:
        end_ts = int(float(end_ts_raw))
        s_date = datetime.datetime.fromtimestamp(start_ts).date()
        e_date = datetime.datetime.fromtimestamp(end_ts).date()
        if s_date == e_date:
            line += f" - <t:{end_ts}:t>"
        else:
            end_label = t("EMBED_END_TIME", guild_id=guild_id)
            line += f"\n**{end_label}:** <t:{end_ts}:F>"
    return line


def _select_event_image_url(
    event_id: str,
    event_conf: dict,
    db_event: dict | None,
) -> str | None:
    """Resolves the pinned or deterministically chosen event banner URL."""
    extra_dto = parse_extra_data(db_event.get("extra_data")) if db_event else None
    if extra_dto and extra_dto.selected_image_url:
        return extra_dto.selected_image_url
    if event_conf.get("selected_image_url"):
        return event_conf.get("selected_image_url")

    db_urls = db_event.get("image_urls") if db_event else None
    target_urls = db_urls or event_conf.get("image_urls")
    if not target_urls:
        return None

    url_list = (
        [u.strip() for u in target_urls.split(",") if u.strip()]
        if isinstance(target_urls, str)
        else [u.strip() for u in target_urls if u and isinstance(u, str)]
    )
    if len(url_list) == 1:
        return url_list[0]
    if not url_list:
        return None

    seed = event_id or (db_event.get("event_id") if db_event else None)
    if seed:
        return random.Random(str(seed)).choice(url_list)
    return random.choice(url_list)


def build_card_container(
    bot: discord.Client,
    event_id: str,
    event_conf: dict,
    db_event: dict | None,
    active_set: dict,
    rsvps: list,
    roster_data: ParticipantRosterData | None = None,
) -> discord.ui.Container:
    """Builds the Discord UI Components V2 Container holding the event details and attendee rosters."""
    guild_id = event_conf.get("guild_id")

    if roster_data is None:
        roster_data = ParticipantFormatter.format_roster(
            active_set=active_set,
            rsvps=rsvps,
            event_conf=event_conf,
            db_event=db_event,
            guild_id=guild_id,
        )

    container_items: list[discord.ui.Item] = []
    lobby_mode = bool(event_conf.get("lobby_mode"))

    desc = event_conf.get("description", "")
    if roster_data.is_full and not (lobby_mode and event_conf.get("start_time")):
        full_label = t("EMBED_FULL", guild_id=guild_id) or "EVENT FULL"
        desc = f"### {WARNING} {full_label}\n{desc}"

    status_cfg = roster_data.computed_status
    status_tags: dict[str, tuple[str, str | None]] = {
        EventStatus.CANCELLED: ("TAG_CANCELLED", "CANCELLED"),
        EventStatus.POSTPONED: ("TAG_POSTPONED", "POSTPONED"),
        EventStatus.DELETED: ("TAG_DELETED", "DELETED"),
        EventStatus.RESCHEDULED: ("TAG_RESCHEDULED", "RESCHEDULED"),
        EventStatus.LOBBY_EXPIRED: ("TAG_LOBBY_EXPIRED", None),
        EventStatus.CLOSED: ("TAG_CLOSED", "CLOSED"),
    }
    title_prefix = ""
    if status_cfg in status_tags:
        tag_key, fallback = status_tags[status_cfg]
        tag_val = t(tag_key, guild_id=guild_id) or fallback
        title_prefix = f"[{tag_val}]"

    title_str = f"### **{title_prefix}**\n" if title_prefix else ""
    raw_title = event_conf.get("title", t("LBL_EVENT", guild_id=guild_id))
    title_str += f"## {raw_title}"
    container_items.append(discord.ui.TextDisplay(title_str))

    if desc:
        container_items.append(discord.ui.TextDisplay(desc))

    start_ts_raw = event_conf.get("start_time") or (
        db_event["start_time"] if db_event and db_event.get("start_time") else None
    )
    end_ts_raw = event_conf.get("end_time") or (
        db_event["end_time"] if db_event and db_event.get("end_time") else None
    )

    time_str = ""
    meta_parts: list[str] = []

    if lobby_mode:
        if start_ts_raw is None and status_cfg == "active":
            cap_disp = int(roster_data.lobby_cap) if roster_data.lobby_cap else "?"
            time_str = t("EMBED_LOBBY_FILL", guild_id=guild_id, cap=cap_disp)
            exp = event_conf.get("lobby_expires_at")
            if exp:
                time_str += "\n" + t(
                    "EMBED_LOBBY_EXPIRES_FROM_PUBLISH",
                    guild_id=guild_id,
                    ts=int(float(exp)),
                )
        elif start_ts_raw is not None:
            start_ts = int(float(start_ts_raw))
            time_str = _format_start_end_lines(start_ts, end_ts_raw, guild_id)
            time_str += f"\n*{t('EMBED_LOBBY_STARTED', guild_id=guild_id)}*"
            meta_parts.append(f"{COUNTDOWN} <t:{start_ts}:R>")
        else:
            time_str = t("EMBED_LOBBY_EXPIRED_BODY", guild_id=guild_id)
    else:
        start_ts = int(float(start_ts_raw or time.time()))
        time_str = _format_start_end_lines(start_ts, end_ts_raw, guild_id)
        meta_parts.append(f"{COUNTDOWN} <t:{start_ts}:R>")

        recurrence = event_conf.get("recurrence_type", "none")
        if recurrence != "none":
            rec_text = t(f"SEL_REC_{recurrence.upper()}", guild_id=guild_id) or recurrence.capitalize()
            meta_parts.append(f"{t('EMBED_RECURRENCE', guild_id=guild_id)}: {rec_text}")

    if meta_parts:
        time_str += f"\n{' • '.join(meta_parts)}"

    container_items.append(discord.ui.TextDisplay(time_str))

    container_items.append(discord.ui.Separator())
    if roster_data.role_sections:
        container_items.append(discord.ui.TextDisplay("\n\n".join(roster_data.role_sections) + "\n\n"))

    if roster_data.waiting_list:
        container_items.append(discord.ui.Separator())
        wait_header = t("EMBED_WAITLIST", guild_id=guild_id)
        wait_str = ", ".join(roster_data.waiting_list)
        container_items.append(discord.ui.TextDisplay(f"**{wait_header} ({len(roster_data.waiting_list)}):**\n{wait_str}"))

    image_url = _select_event_image_url(event_id, event_conf, db_event)
    if image_url:
        if MediaGalleryItem is not None:
            container_items.append(discord.ui.MediaGallery(MediaGalleryItem(media=image_url)))
        else:
            container_items.append(discord.ui.Thumbnail(media=image_url))

    creator_text = t("LBL_SYSTEM", guild_id=guild_id)
    cid = event_conf.get("creator_id")
    if cid and str(cid).isdigit():
        user = bot.get_user(int(cid))
        if user:
            creator_text = f"@{user.display_name}"
    elif cid:
        creator_text = str(cid)

    footer_text = t("EMBED_FOOTER", guild_id=guild_id, event_id=event_id, creator_id=creator_text)

    cal_title = str(event_conf.get("title") or (db_event.get("title") if db_event else t("LBL_EVENT", guild_id=guild_id)) or "")
    cal_desc = str(event_conf.get("description") or (db_event.get("description") if db_event else "") or "")
    cal_start_raw = event_conf.get("start_time") or (db_event.get("start_time") if db_event else None)
    cal_end_ts = event_conf.get("end_time") or (db_event.get("end_time") if db_event else None)

    if lobby_mode and cal_start_raw is None:
        cal_suffix = t("EMBED_LOBBY_NO_CAL_LINKS", guild_id=guild_id)
    else:
        cal_start_ts = float(cal_start_raw) if cal_start_raw is not None else time.time()
        google_url = get_google_calendar_url(cal_title, cal_desc, cal_start_ts, cal_end_ts)
        outlook_url = get_outlook_calendar_url(cal_title, cal_desc, cal_start_ts, cal_end_ts)
        yahoo_url = get_yahoo_calendar_url(cal_title, cal_desc, cal_start_ts, cal_end_ts)
        cal_suffix = f"[Gmail]({google_url}) │ [Yahoo]({yahoo_url}) │ [Outlook]({outlook_url})"

    container_items.append(discord.ui.TextDisplay(f"-# {footer_text} • {cal_suffix}"))

    status_colors: dict[str, str] = {
        EventStatus.CANCELLED: "0xE03B42",
        EventStatus.POSTPONED: "0xFEE75C",
        EventStatus.DELETED: "0x95a5a6",
        EventStatus.CLOSED: "0x95a5a6",
        EventStatus.LOBBY_EXPIRED: "0x95a5a6",
        EventStatus.RESCHEDULED: "0x1FAD5E",
    }
    accent_hex = status_colors.get(status_cfg, str(event_conf.get("color") or "0x40C4FF"))
    accent_color = int(accent_hex.replace("0x", "").replace("#", ""), 16)
    return discord.ui.Container(*container_items, accent_color=accent_color)


def build_card_buttons(
    view,
    event_id: str,
    event_conf: dict,
    db_event: dict | None,
    active_set: dict,
    rsvps: list,
) -> list[discord.ui.ActionRow]:
    """Generates the interactive RSVP and management button rows for the event card."""
    guild_id = event_conf.get("guild_id")
    per_row = active_set.get("buttons_per_row", 5)
    options = active_set.get("options", [])
    rows = []
    current_row_items = []
    added_count = 0

    color_map = {
        "success": discord.ButtonStyle.green,
        "danger": discord.ButtonStyle.red,
        "primary": discord.ButtonStyle.primary,
        "secondary": discord.ButtonStyle.secondary,
    }

    for opt in options:
        if added_count >= 40:
            break
        role_id = opt.get("id")
        if not role_id:
            continue

        label = opt.get("label") if "label" in opt else ""
        if "label_key" in opt:
            label = t(opt["label_key"], guild_id=guild_id, use_template_lang=True)
        elif role_id in ["accepted", "declined", "tentative"]:
            label_key = f"BTN_{role_id.upper()}"
            localized_label = t(label_key, guild_id=guild_id, use_template_lang=True)
            if localized_label != label_key:
                label = localized_label

        btn_style = opt.get("button_style", "both")
        btn_emoji = opt.get("emoji") if btn_style in ["both", "emoji"] else None
        btn_label = label if btn_style in ["both", "label"] else None
        btn_color = color_map.get(str(opt.get("button_color") or ""), discord.ButtonStyle.secondary)

        btn = make_button(
            style=btn_color,
            emoji=to_emoji(btn_emoji) or None,
            label=btn_label or None,
            custom_id=f"{role_id}_{event_id}",
        )

        def create_callback(status_id):
            async def callback(interaction: discord.Interaction):
                await view.handle_rsvp(interaction, status_id)
            return callback

        btn.callback = create_callback(role_id)
        current_row_items.append(btn)
        added_count += 1

        if len(current_row_items) >= per_row:
            rows.append(discord.ui.ActionRow(*current_row_items))
            current_row_items = []

    status = event_conf.get("status", "active") if event_conf else db_event.get("status", "active") if db_event else "active"
    lobby_mode = bool(event_conf.get("lobby_mode"))

    if status == "postponed":
        if current_row_items:
            rows.append(discord.ui.ActionRow(*current_row_items))
        if active_set.get("show_mgmt", True) and added_count < 40:
            mgmt_items = []
            if not (lobby_mode and not event_conf.get("start_time")):
                resched_btn = make_button(label=t("BTN_RESCHEDULE", guild_id=guild_id), style=discord.ButtonStyle.primary, custom_id=f"resched_{event_id}")
                resched_btn.callback = view.reschedule_callback
                mgmt_items.append(resched_btn)
            cancel_btn = make_button(label=t("BTN_CANCEL_EVENT", guild_id=guild_id) or "Cancel", style=discord.ButtonStyle.secondary, custom_id=f"cancel_{event_id}", emoji=None)
            cancel_btn.callback = view.cancel_callback
            mgmt_items.append(cancel_btn)

            rows.append(discord.ui.ActionRow(*mgmt_items))
    else:
        if active_set.get("show_mgmt", True) and added_count < 40:
            mgmt_items = []

            if not (lobby_mode and not event_conf.get("start_time")):
                postpone_btn = make_button(label=t("BTN_POSTPONE_EVENT", guild_id=guild_id) or "Postpone", style=discord.ButtonStyle.secondary, custom_id=f"postpone_{event_id}", emoji=None)
                postpone_btn.callback = view.postpone_callback
                mgmt_items.append(postpone_btn)

            cancel_btn = make_button(label=t("BTN_CANCEL_EVENT", guild_id=guild_id) or "Cancel", style=discord.ButtonStyle.secondary, custom_id=f"cancel_{event_id}", emoji=None)
            cancel_btn.callback = view.cancel_callback
            mgmt_items.append(cancel_btn)

            if len(current_row_items) + len(mgmt_items) <= 5:
                current_row_items.extend(mgmt_items)
                if current_row_items:
                    rows.append(discord.ui.ActionRow(*current_row_items))
            else:
                if current_row_items:
                    rows.append(discord.ui.ActionRow(*current_row_items))
                rows.append(discord.ui.ActionRow(*mgmt_items))
        else:
            if current_row_items:
                rows.append(discord.ui.ActionRow(*current_row_items))

    return rows


def update_button_states(
    view,
    rsvps_list: list,
    event_conf: dict,
    active_set: dict,
    ui_status: str | None = None,
    roster_data: ParticipantRosterData | None = None,
):
    """Disables buttons if capacity limits are reached or if the event status is inactive."""
    status = ui_status or event_conf.get("status", "active")
    all_buttons = iter_view_buttons(view)

    if status in (EventStatus.CANCELLED, EventStatus.POSTPONED, EventStatus.DELETED, EventStatus.LOBBY_EXPIRED, EventStatus.CLOSED):
        for btn in all_buttons:
            allowed_prefix = ("edit_", "delete_", "calendar_", "resched_")
            if status == EventStatus.POSTPONED:
                allowed_prefix += ("cancel_",)
            if not (btn.custom_id or "").startswith(allowed_prefix):
                btn.disabled = True
        return

    use_waiting = event_conf.get("use_waiting_list", True)
    if use_waiting:
        for btn in all_buttons:
            if btn.custom_id and "_" in btn.custom_id and not btn.custom_id.startswith(("edit_", "delete_", "calendar_")):
                btn.disabled = False
        return

    if roster_data is None:
        roster_data = ParticipantFormatter.format_roster(active_set, rsvps_list, event_conf)

    for btn in all_buttons:
        if not btn.custom_id:
            continue
        if btn.custom_id.startswith(("edit_", "delete_", "calendar_")):
            continue

        parts = btn.custom_id.split("_")
        if len(parts) < 2:
            continue
        role_id = "_".join(parts[:-1])

        btn.disabled = False

        if (
            role_id in roster_data.positive_statuses
            and roster_data.eff_event_cap > 0
            and roster_data.total_positive_count >= roster_data.eff_event_cap
        ):
            btn.disabled = True

        role_limit = roster_data.role_limits.get(role_id)
        if role_limit is None:
            opt = next((o for o in active_set.get("options", []) if o["id"] == role_id), None)
            if opt:
                role_limit = opt.get("max_slots")

        if role_limit and role_limit > 0:
            curr_role_count = roster_data.status_counts.get(role_id, 0)
            if curr_role_count >= role_limit:
                btn.disabled = True
