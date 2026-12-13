import os
import logging
import json
import math
import random
import time
import asyncio
import threading
import re
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from io import BytesIO
from pathlib import Path
from typing import List
from dotenv import load_dotenv
from openai import AsyncOpenAI
import discord
from discord import app_commands
from PIL import Image, ImageDraw, ImageFont

load_dotenv()
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
NVIDIA_API_KEY = os.environ["NVIDIA_API_KEY"]
SERVER_TAG_ROLE_ID = 1581093653823094884
logger = logging.getLogger("discord.tag_role")
_missing_role_guilds = set()
_JSON_SAVE_LOCK = threading.RLock()
BASE_DIR = Path(__file__).resolve().parent
WHEEL_FILE = BASE_DIR / "wheel.json"
STICKY_FILE = BASE_DIR / "sticky.json"
TICKET_FILE = BASE_DIR / "ticket.json"
WELCOME_FILE = BASE_DIR / "welcome.json"
EMBED_FILE = BASE_DIR / "embed.json"
RAID_FILE = BASE_DIR / "raid.json"
STATS_FILE = BASE_DIR / "stats.json"
TAG_ROLE_FILE = BASE_DIR / "tag_role.json"
REACTIONS_FILE = BASE_DIR / "reactions.json"
YOUTUBE_FILE = BASE_DIR / "youtube.json"
APPLY_FILE = BASE_DIR / "apply.json"
REVIEWS_FILE = BASE_DIR / "reviews.json"
DEFAULT_PRIZES = [
    {"name": "Nothing", "weight": 75, "color": "#FF1493", "is_win": False, "no_prize": True, "reward_role_id": None},
    {"name": "WATERMARK", "weight": 25, "color": "#FF0000", "is_win": True, "no_prize": False, "reward_role_id": None},
]
ai_client = AsyncOpenAI(
    base_url="https://integrate.api.nvidia.com/v1",
    api_key=NVIDIA_API_KEY,
)
intents = discord.Intents.default()
intents.members = True
intents.presences = True
intents.guild_reactions = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)
_USE_MEMBER_PRIMARY_GUILD = object()


def load_json_file(path, default):
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return default
    except (json.JSONDecodeError, OSError):
        logger.exception("Could not read %s; using defaults", path.name)
        return default


def save_json_file(path, data):
    with _JSON_SAVE_LOCK:
        temporary = path.with_suffix(path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
        os.replace(temporary, path)


wheel_data = load_json_file(WHEEL_FILE, {})
if not isinstance(wheel_data, dict):
    wheel_data = {}
wheel_data.setdefault("cooldown_hours", 23)
wheel_data.setdefault("wheel_name", "Daily Wheel Spin")
wheel_data.setdefault("is_open", True)
wheel_data.setdefault("announce_channel_id", wheel_data.get("winners_channel_id"))
wheel_data.setdefault("allowed_role_id", None)
wheel_data.setdefault("winners_channel_id", None)
wheel_data.setdefault("channel_id", None)
wheel_data.setdefault("message_id", None)
wheel_data.setdefault("guild_id", None)
wheel_data.setdefault("prizes", DEFAULT_PRIZES.copy())
wheel_data.setdefault("cooldowns", {})
wheel_data.setdefault("spin_log", [])
for _prize in wheel_data.get("prizes", []):
    _prize.setdefault("no_prize", not bool(_prize.get("is_win", False)))
    _prize.setdefault("reward_role_id", None)
ticket_data = load_json_file(TICKET_FILE, {})
if not isinstance(ticket_data, dict):
    ticket_data = {}
ticket_data.setdefault("counter", 0)
ticket_data.setdefault("tickets", {})
if not isinstance(ticket_data["tickets"], dict):
    ticket_data["tickets"] = {}
ticket_data.setdefault("active_counts", {})
ticket_data.setdefault("panels", [{
    "panel_id": "default", "guild_id": None, "panel_name": "Support Tickets",
    "transcript_channel": None, "open_tickets_per_member": 1, "display_mode": "Buttons",
    "dropdown_placeholder": "Choose a ticket type", "embed_color": "#D9383A",
    "big_image": "", "small_image": "", "description": "Select a ticket type to contact our team.",
    "channel_id": None, "message_id": None,
    "types": [{"type_id": "general", "label": "General Support", "emoji": "🎟️",
               "short_description": "Get help from the team", "category": None,
               "support_roles": [], "transferable_to_roles": [],
               "welcome_message": "Thanks for opening a ticket. Our team will be with you shortly.",
               "form_enabled": False, "transcript_channel": None, "ask_rating_on_close": False}],
}])
_ticket_counts = {}
for _ticket in ticket_data.get("tickets", {}).values():
    if _ticket.get("status") == "open":
        _owner_key = str(_ticket.get("owner_id"))
        _ticket_counts[_owner_key] = _ticket_counts.get(_owner_key, 0) + 1
ticket_data["active_counts"] = _ticket_counts

welcome_data = load_json_file(WELCOME_FILE, {})
if not isinstance(welcome_data, dict):
    welcome_data = {}
if not WELCOME_FILE.exists():
    save_json_file(WELCOME_FILE, welcome_data)
embed_data = load_json_file(EMBED_FILE, {})
if not isinstance(embed_data, dict):
    embed_data = {}
embed_data.setdefault("default_color", "#0066FF")
embed_data.setdefault("guilds", {})
if not EMBED_FILE.exists():
    save_json_file(EMBED_FILE, embed_data)
raid_data = load_json_file(RAID_FILE, {})
if not isinstance(raid_data, dict):
    raid_data = {}
_RAID_DEFAULTS = {
    "enabled": False, "lockdown_active": False, "max_joins": 8,
    "window_seconds": 10, "min_account_age_days": 3,
    "default_avatar_check": False, "burst_message_limit": 8,
    "burst_mention_limit": 5, "action": "kick", "timeout_minutes": 60,
    "quarantine_role_id": None, "log_channel_id": None,
    "whitelisted_roles": [], "whitelisted_users": [], "recent_joins": [],
    "raid_triggers": 0, "spam_actions": 0, "last_trigger_at": None,
}
for _guild_id, _config in list(raid_data.items()):
    if not isinstance(_config, dict):
        raid_data.pop(_guild_id)
        continue
    for _key, _value in _RAID_DEFAULTS.items():
        _config.setdefault(_key, _value.copy() if isinstance(_value, list) else _value)
if not RAID_FILE.exists():
    save_json_file(RAID_FILE, raid_data)
_raid_message_times = {}
_raid_punish_cooldowns = {}
stats_data = load_json_file(STATS_FILE, {})
if not isinstance(stats_data, dict):
    stats_data = {}
if not STATS_FILE.exists():
    save_json_file(STATS_FILE, stats_data)
STAT_DEFAULT_LABELS = {
    "members": "Members", "bots": "Bots", "humans": "Humans", "online": "Online",
    "roles": "Roles", "channels": "Channels", "boosts": "Boosts",
}
_STATS_RENAME_COOLDOWN = 10
_stats_last_rename = {}
_stats_update_tasks = {}
_stats_update_generations = {}
_stats_channel_locks = {}
tag_role_data = load_json_file(TAG_ROLE_FILE, {})
if not isinstance(tag_role_data, dict):
    tag_role_data = {}
if not TAG_ROLE_FILE.exists():
    save_json_file(TAG_ROLE_FILE, tag_role_data)
reaction_role_data = load_json_file(REACTIONS_FILE, {})
if not isinstance(reaction_role_data, dict):
    reaction_role_data = {}
if not REACTIONS_FILE.exists():
    save_json_file(REACTIONS_FILE, reaction_role_data)
youtube_data = load_json_file(YOUTUBE_FILE, {})
if not isinstance(youtube_data, dict):
    youtube_data = {}
apply_data = load_json_file(APPLY_FILE, {})
if not isinstance(apply_data, dict):
    apply_data = {}
if not APPLY_FILE.exists():
    save_json_file(APPLY_FILE, apply_data)
reviews_data = load_json_file(REVIEWS_FILE, {})
if not isinstance(reviews_data, dict):
    reviews_data = {}
if not REVIEWS_FILE.exists():
    save_json_file(REVIEWS_FILE, reviews_data)
if not YOUTUBE_FILE.exists():
    save_json_file(YOUTUBE_FILE, youtube_data)
_YOUTUBE_POLL_SECONDS = 180
_youtube_poll_task_started = False
HEALTHCHECK_URL = os.getenv("HEALTHCHECK_URL", "").strip()
_healthcheck_task_started = False


def refresh_ticket_counts():
    counts = {}
    for record in ticket_data.get("tickets", {}).values():
        if record.get("status") == "open":
            owner_key = str(record.get("owner_id"))
            counts[owner_key] = counts.get(owner_key, 0) + 1
    ticket_data["active_counts"] = counts
_sticky_loaded = load_json_file(STICKY_FILE, {})
if not isinstance(_sticky_loaded, dict):
    _sticky_loaded = {}
sticky_messages = {}
sticky_configs = {}
for channel_id, saved in _sticky_loaded.items():
    try:
        numeric_channel_id = int(channel_id)
        if isinstance(saved, dict):
            config = {
                "enabled": bool(saved.get("enabled", True)),
                "content": str(saved.get("content", "")),
                "title": saved.get("title"),
                "color": saved.get("color"),
                "last_message_id": saved.get("last_message_id"),
                "cooldown_seconds": max(1, int(saved.get("cooldown_seconds", 5))),
            }
        else:
            # Migrate the legacy [content, message_id] format transparently.
            config = {"enabled": True, "content": str(saved[0]), "title": None,
                      "color": None, "last_message_id": int(saved[1]), "cooldown_seconds": 5}
        sticky_configs[numeric_channel_id] = config
        if config["content"] and config.get("last_message_id"):
            sticky_messages[numeric_channel_id] = (config["content"], int(config["last_message_id"]))
    except (TypeError, ValueError, IndexError, AttributeError):
        logger.warning("Ignoring invalid sticky message entry for channel %s", channel_id)
if not STICKY_FILE.exists():
    save_json_file(STICKY_FILE, {})
_sticky_repost_tasks = {}
_sticky_repost_generations = {}


def save_sticky_configs():
    serialized = {}
    for channel_id, config in sticky_configs.items():
        saved = dict(config)
        current_message = sticky_messages.get(channel_id)
        saved["last_message_id"] = current_message[1] if current_message else None
        serialized[str(channel_id)] = saved
    save_json_file(STICKY_FILE, serialized)


def sticky_embed(config):
    embed = discord.Embed(description=config.get("content") or None)
    if config.get("title"):
        embed.title = str(config["title"])
    if config.get("color"):
        embed.color = discord.Color(int(str(config["color"]).lstrip("#"), 16))
    return embed


async def delete_sticky_post(channel, message_id):
    if not message_id:
        return
    try:
        await channel.get_partial_message(int(message_id)).delete()
    except discord.NotFound:
        pass
    except discord.Forbidden:
        logger.info("Permission denied deleting sticky message %s in channel %s", message_id, channel.id)
    except discord.HTTPException:
        logger.exception("Could not delete sticky message %s in channel %s", message_id, channel.id)


async def post_sticky(channel, config):
    if config.get("title") or config.get("color"):
        return await channel.send(embed=sticky_embed(config))
    return await channel.send(config.get("content", ""))


def schedule_sticky_repost(channel):
    channel_id = channel.id
    _sticky_repost_generations[channel_id] = _sticky_repost_generations.get(channel_id, 0) + 1
    if channel_id not in _sticky_repost_tasks or _sticky_repost_tasks[channel_id].done():
        _sticky_repost_tasks[channel_id] = asyncio.create_task(_sticky_repost_worker(channel))


async def _sticky_repost_worker(channel):
    channel_id = channel.id
    try:
        while True:
            generation = _sticky_repost_generations.get(channel_id, 0)
            config = sticky_configs.get(channel_id)
            if not config or not config.get("enabled"):
                return
            await asyncio.sleep(max(1, int(config.get("cooldown_seconds", 5))))
            if generation != _sticky_repost_generations.get(channel_id, 0):
                continue
            config = sticky_configs.get(channel_id)
            if not config or not config.get("enabled"):
                return
            previous = sticky_messages.get(channel_id)
            if previous:
                await delete_sticky_post(channel, previous[1])
            if generation != _sticky_repost_generations.get(channel_id, 0):
                continue
            config = sticky_configs.get(channel_id)
            if not config or not config.get("enabled"):
                return
            try:
                message = await post_sticky(channel, config)
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Could not repost sticky message in channel %s", channel_id)
                return
            sticky_messages[channel_id] = (config.get("content", ""), message.id)
            save_sticky_configs()
            # If another message arrived while posting, wait for a fresh quiet window.
            if generation == _sticky_repost_generations.get(channel_id, 0):
                return
    except asyncio.CancelledError:
        raise
    finally:
        if _sticky_repost_tasks.get(channel_id) is asyncio.current_task():
            _sticky_repost_tasks.pop(channel_id, None)


def render_wheel_image(winning_index=None):
    size = 720
    center = size // 2
    radius = 270
    image = Image.new("RGB", (size, size), "#0B1220")
    draw = ImageDraw.Draw(image)
    prizes = wheel_data.get("prizes", [])
    total_weight = sum(max(0, int(prize["weight"])) for prize in prizes)
    if not prizes or total_weight <= 0:
        raise ValueError("Configure at least one prize with a positive weight")

    start_angle = -90
    if winning_index is not None:
        total_angle = 360 * sum(int(prizes[i]["weight"]) for i in range(winning_index)) / total_weight
        prize_angle = 360 * int(prizes[winning_index]["weight"]) / total_weight
        start_angle = -90 - total_angle - prize_angle / 2
    divider_start_angle = start_angle
    for prize in prizes:
        sweep = 360 * int(prize["weight"]) / total_weight
        bounds = (center - radius, center - radius, center + radius, center + radius)
        draw.pieslice(bounds, start=start_angle, end=start_angle + sweep, fill=prize["color"])
        mid = start_angle + sweep / 2
        radians = math.radians(mid)
        label_radius = radius * 0.64
        x = center + math.cos(radians) * label_radius
        y = center + math.sin(radians) * label_radius
        label = str(prize["name"])
        try:
            font = ImageFont.truetype("arial.ttf", 25)
        except OSError:
            font = ImageFont.load_default()
        text_layer = Image.new("RGBA", (340, 64), (0, 0, 0, 0))
        text_draw = ImageDraw.Draw(text_layer)
        text_draw.text((170, 32), label, font=font, fill="white", anchor="mm",
                       stroke_width=2, stroke_fill="#111827")
        rotation = mid + 90
        if 90 < rotation % 360 < 270:
            rotation += 180
        text_layer = text_layer.rotate(-rotation, resample=Image.Resampling.BICUBIC, expand=True)
        image.paste(text_layer, (int(x - text_layer.width / 2), int(y - text_layer.height / 2)), text_layer)
        start_angle += sweep

    draw = ImageDraw.Draw(image)
    draw.ellipse((center - radius, center - radius, center + radius, center + radius),
                 outline="white", width=8)
    # Slice dividers radiate from the center.
    angle = divider_start_angle
    for prize in prizes:
        radians = math.radians(angle)
        endpoint = (center + math.cos(radians) * radius, center + math.sin(radians) * radius)
        draw.line((center, center, *endpoint), fill="white", width=4)
        angle += 360 * int(prize["weight"]) / total_weight
    # Center badge and clean wheel emblem.
    draw.ellipse((center - 62, center - 62, center + 62, center + 62),
                 fill="#111827", outline="white", width=5)
    draw.ellipse((center - 13, center - 13, center + 13, center + 13), fill="#F8FAFC")
    for spoke in range(8):
        rad = math.radians(spoke * 45)
        draw.line((center + math.cos(rad) * 18, center + math.sin(rad) * 18,
                   center + math.cos(rad) * 47, center + math.sin(rad) * 47),
                  fill="white", width=5)
    # Fixed downward-pointing indicator at 12 o'clock.
    draw.polygon([(center, center - radius + 6), (center - 24, center - radius - 36),
                  (center + 24, center - radius - 36)], fill="white")
    output = BytesIO()
    image.save(output, format="PNG")
    output.seek(0)
    return output


def wheel_embed():
    embed = discord.Embed(
        title="🎡 {}".format(wheel_data.get("wheel_name", "Daily Wheel Spin")),
        description=("Spin once every {:g} hours and see what you win!".format(
            float(wheel_data.get("cooldown_hours", 23))
        ) if wheel_data.get("is_open", True) else "This wheel is currently closed."),
        color=0xFF0000,
    )
    embed.set_image(url="attachment://wheel.png")
    embed.set_footer(text="Press the button to spin")
    return embed


async def announce_winner(member: discord.Member, prize):
    channel_id = wheel_data.get("announce_channel_id") or wheel_data.get("winners_channel_id")
    if not channel_id:
        logger.warning("Prize %s won, but no winners channel is configured", prize["name"])
        return
    channel = client.get_channel(int(channel_id))
    if channel is None:
        try:
            channel = await client.fetch_channel(int(channel_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Could not fetch configured winners channel %s", channel_id)
            return
    embed = discord.Embed(
        title="🎉 Wheel Prize Won!",
        description=f"{member.mention} won **{prize['name']}**!",
        color=discord.Color.gold(),
        timestamp=datetime.now(timezone.utc),
    )
    if member.display_avatar:
        embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text="Daily Wheel Spin")
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions(users=True))
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not announce winner in channel %s", channel_id)


class WheelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="🎡 Spin",
        style=discord.ButtonStyle.success,
        custom_id="daily_wheel_spin",
    )
    async def spin(self, interaction: discord.Interaction, button: discord.ui.Button):
        await perform_wheel_spin(interaction)


async def perform_wheel_spin(interaction):
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        await interaction.response.send_message("This wheel can only be used in its server.", ephemeral=True)
        return
    if wheel_data.get("guild_id") and guild.id != int(wheel_data["guild_id"]):
        await interaction.response.send_message("This wheel is configured for another server.", ephemeral=True)
        return
    if not wheel_data.get("is_open", True):
        await interaction.response.send_message("The wheel is currently closed.", ephemeral=True)
        return

    role_id = wheel_data.get("allowed_role_id")
    if role_id:
        role = guild.get_role(int(role_id))
        if role is None:
            await interaction.response.send_message("The required spin role was deleted; contact an administrator.", ephemeral=True)
            return
        if role not in member.roles:
            await interaction.response.send_message("You need the {} role to spin.".format(role.mention), ephemeral=True)
            return

    now = time.time()
    last_spin = wheel_data.get("cooldowns", {}).get(str(member.id))
    ready_at = float(last_spin) + float(wheel_data.get("cooldown_hours", 23)) * 3600 if last_spin is not None else 0
    if now < ready_at:
        await interaction.response.send_message("You can spin again <t:{}:R>.".format(int(ready_at)), ephemeral=True)
        return

    prizes = wheel_data.get("prizes", [])
    if not prizes:
        await interaction.response.send_message("No prizes are configured yet.", ephemeral=True)
        return
    try:
        winning_index = random.choices(range(len(prizes)), weights=[int(item["weight"]) for item in prizes], k=1)[0]
        prize = prizes[winning_index]
        if int(prize.get("weight", 0)) <= 0:
            raise ValueError("Prize weights must be positive")
    except (ValueError, KeyError, TypeError):
        logger.exception("Wheel prizes have invalid weights")
        await interaction.response.send_message("The wheel is misconfigured. Contact an administrator.", ephemeral=True)
        return

    no_prize = bool(prize.get("no_prize", False))
    wheel_data.setdefault("cooldowns", {})[str(member.id)] = now
    spin_log = wheel_data.setdefault("spin_log", [])
    spin_log.append({"timestamp": now, "user_id": member.id, "prize": prize.get("name", "Prize")})
    wheel_data["spin_log"] = [item for item in spin_log if now - float(item.get("timestamp", 0)) < 7 * 86400]
    save_json_file(WHEEL_FILE, wheel_data)

    await interaction.response.defer(ephemeral=True)
    try:
        file = discord.File(render_wheel_image(winning_index), filename="spin-result.png")
        await interaction.followup.send(
            "🎡 You landed on **{}**!{}".format(prize.get("name", "Prize"), " (no prize)" if no_prize else ""),
            file=file,
            ephemeral=True,
        )
    except (ValueError, discord.HTTPException):
        logger.exception("Could not render/send spun wheel result")
        await interaction.followup.send("You landed on **{}**!".format(prize.get("name", "Prize")), ephemeral=True)

    if no_prize:
        return
    reward_role_id = prize.get("reward_role_id")
    if reward_role_id:
        reward_role = guild.get_role(int(reward_role_id))
        if reward_role is None:
            logger.warning("Prize role %s no longer exists in guild %s", reward_role_id, guild.id)
        else:
            try:
                await member.add_roles(reward_role, reason="Daily wheel prize: {}".format(prize.get("name", "Prize")))
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Could not assign wheel prize role %s to member %s", reward_role_id, member.id)
    await announce_winner(member, prize)


@tree.command(name="spin", description="Spin the daily wheel")
async def spin_command(interaction: discord.Interaction):
    await perform_wheel_spin(interaction)


wheel_group = app_commands.Group(name="wheel", description="Configure and manage the daily spin wheel")


async def require_wheel_admin(interaction: discord.Interaction) -> bool:
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("This command is for server administrators only.", ephemeral=True)
        return False
    return True


async def update_wheel_panel():
    channel_id = wheel_data.get("channel_id")
    message_id = wheel_data.get("message_id")
    if not channel_id or not message_id:
        return False
    channel = client.get_channel(int(channel_id))
    if channel is None:
        try:
            channel = await client.fetch_channel(int(channel_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Could not fetch active wheel channel %s", channel_id)
            return False
    try:
        message = await channel.fetch_message(int(message_id))
        image = discord.File(render_wheel_image(), filename="wheel.png")
        await message.edit(embed=wheel_embed(), view=WheelView(), attachments=[image])
        return True
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError):
        logger.exception("Could not update active wheel panel in channel %s", channel_id)
        return False


def ticket_color(panel):
    try:
        return int(str(panel.get("embed_color", "#D9383A")).lstrip("#"), 16)
    except ValueError:
        return 0xD9383A


def ticket_panel_embed(panel):
    embed = discord.Embed(title=panel.get("panel_name", "Support Tickets"),
                          description=panel.get("description", "Select a ticket type to contact our team."),
                          color=ticket_color(panel))
    if panel.get("display_mode") in ("Buttons with a list", "Dropdown menu"):
        listing = "\n".join("{} **{}** — {}".format(item.get("emoji", "🎟️"), item["label"],
                                                   item.get("short_description", ""))
                            for item in panel.get("types", []))
        if listing:
            embed.add_field(name="Available ticket types", value=listing[:1024], inline=False)
    if panel.get("big_image"):
        embed.set_image(url=panel["big_image"])
    if panel.get("small_image"):
        embed.set_thumbnail(url=panel["small_image"])
    return embed


def find_ticket_panel(panel_id, guild_id=None):
    for panel in ticket_data.get("panels", []):
        if panel.get("panel_id") == panel_id and (guild_id is None or int(panel.get("guild_id") or 0) == int(guild_id)):
            return panel
    return None


def find_ticket_type(panel, type_id):
    return next((item for item in panel.get("types", []) if item.get("type_id") == type_id), None)


async def ticket_type_selected(interaction, panel_id, type_id):
    panel = find_ticket_panel(panel_id, interaction.guild_id)
    ticket_type = find_ticket_type(panel, type_id) if panel else None
    if panel is None or ticket_type is None:
        await interaction.response.send_message("This ticket panel is no longer configured.", ephemeral=True)
        return
    if ticket_type.get("form_enabled"):
        await interaction.response.send_modal(TicketFormModal(panel_id, type_id))
    else:
        await create_ticket(interaction, panel, ticket_type)


class TicketTypeSelect(discord.ui.Select):
    def __init__(self, panel):
        options = []
        for item in panel.get("types", [])[:25]:
            options.append(discord.SelectOption(
                label=item["label"][:100], value=item["type_id"],
                description=item.get("short_description", "")[:100] or None,
                emoji=item.get("emoji") or None,
            ))
        super().__init__(placeholder=panel.get("dropdown_placeholder", "Choose a ticket type")[:150],
                         min_values=1, max_values=1, options=options,
                         custom_id="ticket_select_{}".format(panel.get("panel_id", "default")))
        self.panel_id = panel.get("panel_id", "default")

    async def callback(self, interaction):
        await ticket_type_selected(interaction, self.panel_id, self.values[0])


class TicketPanelView(discord.ui.View):
    def __init__(self, panel):
        super().__init__(timeout=None)
        self.panel_id = panel.get("panel_id", "default")
        if panel.get("display_mode") == "Dropdown menu":
            self.add_item(TicketTypeSelect(panel))
        else:
            for ticket_type in panel.get("types", [])[:25]:
                button = discord.ui.Button(
                    label=ticket_type["label"][:80], emoji=ticket_type.get("emoji") or None,
                    style=discord.ButtonStyle.primary,
                    custom_id="ticket_open_{}_{}".format(self.panel_id, ticket_type["type_id"]),
                )
                async def callback(interaction, pid=self.panel_id, tid=ticket_type["type_id"]):
                    await ticket_type_selected(interaction, pid, tid)
                button.callback = callback
                self.add_item(button)


class TicketFormModal(discord.ui.Modal):
    def __init__(self, panel_id, type_id):
        super().__init__(title="Open a support ticket")
        self.panel_id = panel_id
        self.type_id = type_id
        self.subject = discord.ui.TextInput(label="Subject", max_length=100, required=True)
        self.details = discord.ui.TextInput(label="How can we help?", style=discord.TextStyle.paragraph,
                                            max_length=1500, required=True)
        self.add_item(self.subject)
        self.add_item(self.details)

    async def on_submit(self, interaction):
        panel = find_ticket_panel(self.panel_id, interaction.guild_id)
        ticket_type = find_ticket_type(panel, self.type_id) if panel else None
        if panel is None or ticket_type is None:
            await interaction.response.send_message("This ticket type is no longer available.", ephemeral=True)
            return
        await create_ticket(interaction, panel, ticket_type,
                            {"Subject": self.subject.value, "Details": self.details.value})


class TicketTransferSelect(discord.ui.Select):
    def __init__(self, channel_id, roles):
        options = [discord.SelectOption(label=role.name[:100], value=str(role.id)) for role in roles[:25]]
        super().__init__(placeholder="Choose a role to transfer this ticket to", min_values=1, max_values=1,
                         options=options, custom_id="ticket_transfer_select_{}".format(channel_id))
        self.channel_id = channel_id

    async def callback(self, interaction):
        record = ticket_data.get("tickets", {}).get(str(self.channel_id))
        if not record:
            await interaction.response.send_message("Ticket record not found.", ephemeral=True)
            return
        channel = interaction.channel
        role = interaction.guild.get_role(int(self.values[0]))
        if role is None or channel is None:
            await interaction.response.send_message("That transfer role is unavailable.", ephemeral=True)
            return
        await channel.set_permissions(role, view_channel=True, send_messages=True, read_message_history=True)
        record["transferred_role_id"] = role.id
        save_json_file(TICKET_FILE, ticket_data)
        await interaction.response.send_message("Ticket transferred to {}.".format(role.mention), ephemeral=True)
        await channel.send("Ticket transferred to {}.".format(role.mention), allowed_mentions=discord.AllowedMentions(roles=True))


class TicketTransferView(discord.ui.View):
    def __init__(self, channel_id, roles):
        super().__init__(timeout=120)
        self.add_item(TicketTransferSelect(channel_id, roles))


class TicketControlsView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def staff_access(self, record, member):
        if member.guild_permissions.administrator:
            return True
        member_role_ids = {role.id for role in member.roles}
        return any(int(role_id) in member_role_ids for role_id in record.get("support_roles", []))

    @discord.ui.button(label="Claim", style=discord.ButtonStyle.success, custom_id="ticket_claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        record = ticket_data.get("tickets", {}).get(str(interaction.channel_id))
        if not record or record.get("status") != "open":
            await interaction.response.send_message("This ticket is closed or untracked.", ephemeral=True)
            return
        if not self.staff_access(record, interaction.user):
            await interaction.response.send_message("Only support staff can claim tickets.", ephemeral=True)
            return
        record["claimed_by"] = interaction.user.id
        save_json_file(TICKET_FILE, ticket_data)
        await interaction.response.send_message("Ticket claimed by {}.".format(interaction.user.mention))

    @discord.ui.button(label="Transfer", style=discord.ButtonStyle.primary, custom_id="ticket_transfer")
    async def transfer(self, interaction: discord.Interaction, button: discord.ui.Button):
        record = ticket_data.get("tickets", {}).get(str(interaction.channel_id))
        if not record or not self.staff_access(record, interaction.user):
            await interaction.response.send_message("Only support staff can transfer this ticket.", ephemeral=True)
            return
        roles = [interaction.guild.get_role(int(role_id)) for role_id in record.get("transferable_to_roles", [])]
        roles = [role for role in roles if role is not None]
        if not roles:
            await interaction.response.send_message("No transfer roles are configured for this ticket type.", ephemeral=True)
            return
        await interaction.response.send_message("Select the destination team:", view=TicketTransferView(interaction.channel_id, roles), ephemeral=True)

    @discord.ui.button(label="Tag", style=discord.ButtonStyle.secondary, custom_id="ticket_tag")
    async def tag(self, interaction: discord.Interaction, button: discord.ui.Button):
        record = ticket_data.get("tickets", {}).get(str(interaction.channel_id))
        if not record or not self.staff_access(record, interaction.user):
            await interaction.response.send_message("Only support staff can tag this ticket.", ephemeral=True)
            return
        tags = ["open", "urgent", "waiting", "resolved"]
        current = record.get("tag", "open")
        record["tag"] = tags[(tags.index(current) + 1) % len(tags)] if current in tags else "open"
        channel = interaction.channel
        await channel.edit(name="ticket-{}-{:04d}".format(record["tag"], record["number"]))
        save_json_file(TICKET_FILE, ticket_data)
        await interaction.response.send_message("Ticket tagged **{}**.".format(record["tag"]), ephemeral=True)

    @discord.ui.button(label="Close", style=discord.ButtonStyle.danger, custom_id="ticket_close")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button):
        record = ticket_data.get("tickets", {}).get(str(interaction.channel_id))
        if not record or record.get("status") != "open":
            await interaction.response.send_message("This ticket is already closed or untracked.", ephemeral=True)
            return
        is_owner = interaction.user.id == int(record["owner_id"])
        if not is_owner and not self.staff_access(record, interaction.user):
            await interaction.response.send_message("Only the opener or support staff can close this ticket.", ephemeral=True)
            return
        await close_ticket(interaction, record)


class TicketRatingView(discord.ui.View):
    def __init__(self, ticket_key):
        super().__init__(timeout=86400)
        self.ticket_key = ticket_key
        for score in range(1, 6):
            button = discord.ui.Button(label="⭐" * score, style=discord.ButtonStyle.secondary,
                                       custom_id="ticket_rating_{}_{}".format(ticket_key, score))
            async def callback(interaction, value=score):
                record = ticket_data.get("tickets", {}).get(str(self.ticket_key))
                if record:
                    record["rating"] = value
                    save_json_file(TICKET_FILE, ticket_data)
                await interaction.response.send_message("Thanks for rating your support!", ephemeral=True)
                self.stop()
            button.callback = callback
            self.add_item(button)


async def create_ticket(interaction, panel, ticket_type, answers=None):
    guild = interaction.guild
    member = interaction.user
    if guild is None or not isinstance(member, discord.Member):
        await interaction.response.send_message("Tickets can only be opened inside a server.", ephemeral=True)
        return
    active = [record for record in ticket_data.get("tickets", {}).values()
              if record.get("status") == "open" and int(record.get("guild_id", 0)) == guild.id
              and int(record.get("owner_id", 0)) == member.id]
    limit = int(panel.get("open_tickets_per_member", 1))
    if len(active) >= limit:
        await interaction.response.send_message("You already have the maximum of {} open ticket(s).".format(limit), ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    number = int(ticket_data.get("counter", 0)) + 1
    ticket_data["counter"] = number
    save_json_file(TICKET_FILE, ticket_data)
    category_id = ticket_type.get("category")
    category = guild.get_channel(int(category_id)) if category_id else None
    if category is not None and not isinstance(category, discord.CategoryChannel):
        category = None
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        member: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True),
    }
    bot_member = guild.get_member(client.user.id) if client.user else None
    if bot_member:
        overwrites[bot_member] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, manage_channels=True)
    for role_id in ticket_type.get("support_roles", []):
        role = guild.get_role(int(role_id))
        if role:
            overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    clean_label = "".join(ch.lower() if ch.isalnum() else "-" for ch in ticket_type["label"]).strip("-")[:28] or "support"
    channel_name = "ticket-{:04d}-{}".format(number, clean_label)
    try:
        channel = await guild.create_text_channel(channel_name, category=category, overwrites=overwrites,
                                                  reason="Ticket opened by {}".format(member))
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not create ticket channel for member %s", member.id)
        await interaction.followup.send("I couldn't create the ticket channel. Check my Manage Channels permission.", ephemeral=True)
        return
    record = {
        "number": number, "guild_id": guild.id, "owner_id": member.id,
        "panel_id": panel.get("panel_id", "default"), "type_id": ticket_type["type_id"],
        "type_label": ticket_type["label"], "channel_id": channel.id,
        "status": "open", "created_at": time.time(), "claimed_by": None,
        "tag": "open", "support_roles": list(ticket_type.get("support_roles", [])),
        "transferable_to_roles": list(ticket_type.get("transferable_to_roles", [])),
        "transcript_channel": ticket_type.get("transcript_channel") or panel.get("transcript_channel"),
        "ask_rating_on_close": bool(ticket_type.get("ask_rating_on_close", False)),
    }
    ticket_data.setdefault("tickets", {})[str(channel.id)] = record
    refresh_ticket_counts()
    save_json_file(TICKET_FILE, ticket_data)
    description = ticket_type.get("welcome_message") or "A member of the support team will be with you shortly."
    embed = discord.Embed(title="{} · Ticket #{:04d}".format(ticket_type["label"], number),
                          description=description, color=ticket_color(panel),
                          timestamp=datetime.now(timezone.utc))
    embed.add_field(name="Opened by", value=member.mention)
    if answers:
        embed.add_field(name="Subject", value=answers["Subject"], inline=False)
        embed.add_field(name="Details", value=answers["Details"][:1024], inline=False)
    embed.set_footer(text="Use the controls below to manage this ticket")
    role_mentions = ["<@&{}>".format(role_id) for role_id in ticket_type.get("support_roles", [])]
    content = "{} {}".format(member.mention, " ".join(role_mentions)).strip()
    allowed = discord.AllowedMentions(users=True, roles=True, everyone=False)
    try:
        await channel.send(content=content, embed=embed, view=TicketControlsView(), allowed_mentions=allowed)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Ticket channel %s created but welcome message failed", channel.id)
    await interaction.followup.send("Your ticket is ready: {}".format(channel.mention), ephemeral=True)


async def close_ticket(interaction, record):
    channel = interaction.channel
    await interaction.response.defer(ephemeral=True)
    record["status"] = "closed"
    record["closed_at"] = time.time()
    record["closed_by"] = interaction.user.id
    refresh_ticket_counts()
    save_json_file(TICKET_FILE, ticket_data)
    transcript_channel_id = record.get("transcript_channel")
    if transcript_channel_id:
        transcript_channel = client.get_channel(int(transcript_channel_id))
        if transcript_channel is None:
            try:
                transcript_channel = await client.fetch_channel(int(transcript_channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                logger.exception("Ticket transcript channel %s is unavailable", transcript_channel_id)
                transcript_channel = None
        if transcript_channel:
            lines = []
            try:
                async for message in channel.history(limit=1000, oldest_first=True):
                    stamp = message.created_at.strftime("%Y-%m-%d %H:%M:%S UTC")
                    body = message.content or ""
                    if message.attachments:
                        body += " [attachments: {}]".format(", ".join(a.url for a in message.attachments))
                    lines.append("[{}] {}: {}".format(stamp, message.author, body))
                transcript = "\n".join(lines).encode("utf-8") or b"No messages recorded."
                await transcript_channel.send(
                    content="Transcript for ticket #{:04d} ({})".format(record["number"], channel.mention),
                    file=discord.File(BytesIO(transcript), filename="ticket-{:04d}.txt".format(record["number"])),
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Failed to upload transcript for ticket %s", channel.id)
    owner = interaction.guild.get_member(int(record["owner_id"]))
    if owner and record.get("ask_rating_on_close"):
        try:
            await owner.send("How was your support experience?", view=TicketRatingView(channel.id))
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not DM ticket rating request to member %s", owner.id)
    try:
        await channel.send("Ticket closed by {}. Closing and deleting this ticket in 5 seconds...".format(
            interaction.user.mention))
    except discord.NotFound:
        logger.info("Ticket channel %s was already deleted during close", channel.id)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not post the closing notice in ticket channel %s", channel.id)
    try:
        await interaction.followup.send("Ticket closed. This channel will be deleted in 5 seconds.", ephemeral=True)
    except discord.HTTPException:
        logger.exception("Could not send close confirmation for ticket %s", channel.id)
    await asyncio.sleep(5)
    try:
        await channel.delete(reason="Ticket #{:04d} closed by {}".format(record["number"], interaction.user))
        record["channel_deleted_at"] = time.time()
        record.pop("delete_failed", None)
        save_json_file(TICKET_FILE, ticket_data)
    except discord.NotFound:
        record["channel_deleted_at"] = time.time()
        save_json_file(TICKET_FILE, ticket_data)
        logger.info("Ticket channel %s was already deleted", channel.id)
    except discord.Forbidden:
        record["delete_failed"] = True
        save_json_file(TICKET_FILE, ticket_data)
        logger.exception("Missing permission to delete closed ticket channel %s", channel.id)
    except discord.HTTPException:
        record["delete_failed"] = True
        save_json_file(TICKET_FILE, ticket_data)
        logger.exception("Could not delete closed ticket channel %s", channel.id)


async def update_ticket_panel(panel):
    channel_id, message_id = panel.get("channel_id"), panel.get("message_id")
    if not channel_id or not message_id:
        return False
    channel = client.get_channel(int(channel_id))
    if channel is None:
        channel = await client.fetch_channel(int(channel_id))
    message = await channel.fetch_message(int(message_id))
    await message.edit(embed=ticket_panel_embed(panel), view=TicketPanelView(panel))
    return True


async def post_ticket_panel(guild_id, channel_id, panel_id="default"):
    panel = find_ticket_panel(panel_id, guild_id)
    if panel is None:
        raise ValueError("Save a ticket panel configuration first")
    guild = client.get_guild(int(guild_id))
    channel = guild.get_channel(int(channel_id)) if guild else None
    if guild is None or channel is None or not isinstance(channel, discord.TextChannel):
        raise ValueError("Target channel is not available in the selected server")
    message = await channel.send(embed=ticket_panel_embed(panel), view=TicketPanelView(panel))
    panel["channel_id"] = channel.id
    panel["message_id"] = message.id
    save_json_file(TICKET_FILE, ticket_data)
    return message.jump_url


def get_apply_config(guild_id):
    key = str(guild_id)
    config = apply_data.get(key)
    if not isinstance(config, dict):
        config = {
            "channel_id": None,
            "message_id": None,
            "submission_channel_id": None,
            "embed_title": "Server Application",
            "embed_description": "Click the button below to submit an application or suggestion.",
            "embed_color": "#0066FF",
            "button_label": "Submit",
            "button_style": "primary",
            "questions": ["What would you like to submit?"],
            "applications": [],
        }
        apply_data[key] = config
    config.setdefault("channel_id", None)
    config.setdefault("message_id", None)
    config.setdefault("submission_channel_id", None)
    config.setdefault("embed_title", "Server Application")
    config.setdefault("embed_description", "Click the button below to submit an application or suggestion.")
    config.setdefault("embed_color", "#0066FF")
    config.setdefault("button_label", "Submit")
    config.setdefault("button_style", "primary")
    config.setdefault("questions", ["What would you like to submit?"])
    config.setdefault("applications", [])
    if not isinstance(config.get("questions"), list) or not 1 <= len(config["questions"]) <= 5:
        config["questions"] = ["What would you like to submit?"]
    if not isinstance(config.get("applications"), list):
        config["applications"] = []
    return config


def apply_embed_color(config):
    try:
        value = str(config.get("embed_color", "#0066FF")).strip().lstrip("#")
        if len(value) == 6 and all(char in "0123456789abcdefABCDEF" for char in value):
            return int(value, 16)
    except (TypeError, ValueError):
        pass
    return 0x0066FF


def apply_panel_embed(config):
    embed = discord.Embed(
        title=(config.get("embed_title") or "Application / Suggestion")[:256],
        description=(config.get("embed_description") or "Click below to open the form.")[:4000],
        color=apply_embed_color(config),
    )
    embed.set_footer(text="{} question(s) · Your response is sent privately".format(len(config.get("questions", []))))
    return embed


_APPLY_BUTTON_STYLES = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}


class ApplySubmissionModal(discord.ui.Modal):
    def __init__(self, guild_id, questions):
        super().__init__(title="Application / Suggestion")
        self.guild_id = int(guild_id)
        self.questions = list(questions[:5])
        self.answer_inputs = []
        for index, question in enumerate(self.questions):
            text_input = discord.ui.TextInput(
                label=str(question)[:45],
                style=discord.TextStyle.paragraph if len(self.questions) == 1 else discord.TextStyle.short,
                required=True,
                max_length=1000,
                custom_id="apply_answer_{}".format(index),
            )
            self.answer_inputs.append(text_input)
            self.add_item(text_input)

    async def on_submit(self, interaction):
        if interaction.guild is None or interaction.guild.id != self.guild_id:
            await interaction.response.send_message("This form belongs to a different server.", ephemeral=True)
            return
        config = get_apply_config(self.guild_id)
        answers = [
            {"question": question, "answer": text_input.value}
            for question, text_input in zip(self.questions, self.answer_inputs)
        ]
        application = {
            "id": str(time.time_ns()),
            "user_id": interaction.user.id,
            "answers": answers,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "pending",
        }
        config.setdefault("applications", []).append(application)
        save_json_file(APPLY_FILE, apply_data)

        target_id = config.get("submission_channel_id")
        channel = interaction.guild.get_channel(int(target_id)) if target_id else None
        if channel is None and target_id:
            try:
                channel = await client.fetch_channel(int(target_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError, TypeError):
                logger.exception("Could not fetch application submission channel %s", target_id)

        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            application["status"] = "delivery_failed"
            save_json_file(APPLY_FILE, apply_data)
            await interaction.response.send_message(
                "Your response was saved, but the server's submission channel is unavailable. Please contact an administrator.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="New application / suggestion",
            color=apply_embed_color(config),
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_author(name="{} · {}".format(interaction.user, interaction.user.id),
                         icon_url=interaction.user.display_avatar.url)
        for answer in answers:
            embed.add_field(
                name=str(answer["question"])[:256],
                value=str(answer["answer"])[:1024] or "(empty)",
                inline=False,
            )
        embed.set_footer(text="Submission ID: {} · Status: pending".format(application["id"]))
        try:
            posted = await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            application["message_id"] = posted.id
            save_json_file(APPLY_FILE, apply_data)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not post application %s in channel %s", application["id"], target_id)
            application["status"] = "delivery_failed"
            save_json_file(APPLY_FILE, apply_data)
            await interaction.response.send_message(
                "Your response was saved, but I couldn't deliver it to the staff channel. Please contact an administrator.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message("Your response was submitted successfully. Thank you!", ephemeral=True)


class ApplyPanelView(discord.ui.View):
    def __init__(self, guild_id=None):
        super().__init__(timeout=None)
        self.guild_id = int(guild_id) if guild_id is not None else None
        button = self.children[0]
        config = get_apply_config(self.guild_id) if self.guild_id is not None else None
        if config:
            button.label = (config.get("button_label") or "Submit")[:80]
            button.style = _APPLY_BUTTON_STYLES.get(config.get("button_style"), discord.ButtonStyle.primary)

    @discord.ui.button(label="Submit", style=discord.ButtonStyle.primary, custom_id="krypton_apply_open")
    async def open_form(self, interaction, button):
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.response.send_message("This form can only be used in a server.", ephemeral=True)
            return
        config = get_apply_config(guild_id)
        questions = config.get("questions", [])
        if not questions or len(questions) > 5:
            await interaction.response.send_message("This form is not configured correctly. Please contact an administrator.", ephemeral=True)
            return
        await interaction.response.send_modal(ApplySubmissionModal(guild_id, questions))


async def require_apply_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure this panel.", ephemeral=True)
        return False
    return True


async def refresh_apply_panel(guild_id):
    config = get_apply_config(guild_id)
    channel_id = config.get("channel_id")
    message_id = config.get("message_id")
    if not channel_id or not message_id:
        return False
    channel = client.get_channel(int(channel_id))
    if channel is None:
        channel = await client.fetch_channel(int(channel_id))
    if not isinstance(channel, discord.TextChannel):
        return False
    try:
        message = await channel.fetch_message(int(message_id))
    except discord.NotFound:
        config["message_id"] = None
        save_json_file(APPLY_FILE, apply_data)
        return False
    await message.edit(embed=apply_panel_embed(config), view=ApplyPanelView(guild_id))
    return True


async def post_or_update_apply_panel(guild_id):
    config = get_apply_config(guild_id)
    channel_id = config.get("channel_id")
    if not channel_id:
        raise ValueError("Set the panel and submission channels first with /apply set-channel")
    guild = client.get_guild(int(guild_id))
    channel = guild.get_channel(int(channel_id)) if guild else None
    if channel is None:
        channel = await client.fetch_channel(int(channel_id))
    if not isinstance(channel, discord.TextChannel):
        raise ValueError("The configured panel channel is unavailable")
    if config.get("message_id"):
        try:
            message = await channel.fetch_message(int(config["message_id"]))
            await message.edit(embed=apply_panel_embed(config), view=ApplyPanelView(guild_id))
        except discord.NotFound:
            config["message_id"] = None
    if not config.get("message_id"):
        message = await channel.send(embed=apply_panel_embed(config), view=ApplyPanelView(guild_id))
        config["message_id"] = message.id
    save_json_file(APPLY_FILE, apply_data)
    return message.jump_url


apply_group = app_commands.Group(name="apply", description="Configure an application or suggestion form")


@apply_group.command(name="set-channel", description="Choose panel and submission channels")
@app_commands.default_permissions(administrator=True)
async def apply_set_channel(interaction: discord.Interaction, panel_channel: discord.TextChannel,
                            submission_channel: discord.TextChannel):
    if not await require_apply_admin(interaction):
        return
    config = get_apply_config(interaction.guild.id)
    panel_changed = config.get("channel_id") != panel_channel.id
    config["channel_id"] = panel_channel.id
    config["submission_channel_id"] = submission_channel.id
    if panel_changed:
        config["message_id"] = None
    save_json_file(APPLY_FILE, apply_data)
    await interaction.response.send_message(
        "Panel channel set to {} and submissions will go to {}. Use /apply send to post the panel.".format(
            panel_channel.mention, submission_channel.mention), ephemeral=True)


@apply_group.command(name="set-embed", description="Update the panel title, description, or color")
@app_commands.default_permissions(administrator=True)
async def apply_set_embed(interaction: discord.Interaction, title: str = None,
                          description: str = None, color: str = None):
    if not await require_apply_admin(interaction):
        return
    config = get_apply_config(interaction.guild.id)
    if title is not None:
        config["embed_title"] = title.strip()[:256] or "Application / Suggestion"
    if description is not None:
        config["embed_description"] = description[:4000]
    if color is not None:
        normalized = color.strip().lstrip("#")
        if len(normalized) != 6 or any(char not in "0123456789abcdefABCDEF" for char in normalized):
            await interaction.response.send_message("Color must be a six-digit hex value, such as #0066FF.", ephemeral=True)
            return
        config["embed_color"] = "#" + normalized.upper()
    save_json_file(APPLY_FILE, apply_data)
    updated = False
    try:
        updated = await refresh_apply_panel(interaction.guild.id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError, TypeError):
        logger.exception("Could not refresh application panel for guild %s", interaction.guild.id)
    await interaction.response.send_message(
        "Panel embed settings saved{}.".format(" and the posted panel was refreshed" if updated else ""), ephemeral=True)


@apply_group.command(name="set-button", description="Update the form button label and style")
@app_commands.default_permissions(administrator=True)
@app_commands.choices(style=[
    app_commands.Choice(name="Primary", value="primary"),
    app_commands.Choice(name="Secondary", value="secondary"),
    app_commands.Choice(name="Success", value="success"),
    app_commands.Choice(name="Danger", value="danger"),
])
async def apply_set_button(interaction: discord.Interaction, label: str, style: str = "primary"):
    if not await require_apply_admin(interaction):
        return
    if style not in _APPLY_BUTTON_STYLES:
        await interaction.response.send_message("Choose primary, secondary, success, or danger.", ephemeral=True)
        return
    label = label.strip()
    if not label or len(label) > 80:
        await interaction.response.send_message("Button labels must be 1–80 characters.", ephemeral=True)
        return
    config = get_apply_config(interaction.guild.id)
    config["button_label"] = label
    config["button_style"] = style
    save_json_file(APPLY_FILE, apply_data)
    updated = False
    try:
        updated = await refresh_apply_panel(interaction.guild.id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError, TypeError):
        logger.exception("Could not refresh application panel for guild %s", interaction.guild.id)
    await interaction.response.send_message(
        "Button settings saved{}.".format(" and the posted panel was refreshed" if updated else ""), ephemeral=True)


@apply_group.command(name="set-questions", description="Set up to five form questions separated by | or ;")
@app_commands.default_permissions(administrator=True)
async def apply_set_questions(interaction: discord.Interaction, questions: str):
    if not await require_apply_admin(interaction):
        return
    separator = "|" if "|" in questions else ";"
    parsed = [item.strip() for item in questions.split(separator) if item.strip()]
    if not parsed or len(parsed) > 5:
        await interaction.response.send_message("Provide 1–5 questions separated with | or ;.", ephemeral=True)
        return
    if any(len(item) > 45 for item in parsed):
        await interaction.response.send_message("Each question must be 45 characters or fewer (Discord modal limit).", ephemeral=True)
        return
    config = get_apply_config(interaction.guild.id)
    config["questions"] = parsed
    save_json_file(APPLY_FILE, apply_data)
    updated = False
    try:
        updated = await refresh_apply_panel(interaction.guild.id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError, TypeError):
        logger.exception("Could not refresh application panel after question update for guild %s", interaction.guild.id)
    await interaction.response.send_message(
        "Saved {} form question(s) to apply.json{}.".format(
            len(parsed), " and refreshed the panel" if updated else ""), ephemeral=True)


@apply_group.command(name="send", description="Post or update the application panel")
@app_commands.default_permissions(administrator=True)
async def apply_send(interaction: discord.Interaction):
    if not await require_apply_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        url = await post_or_update_apply_panel(interaction.guild.id)
        await interaction.followup.send("Application panel posted/updated: {}".format(url), ephemeral=True)
    except (ValueError, discord.Forbidden, discord.NotFound, discord.HTTPException, TypeError):
        logger.exception("Could not post application panel for guild %s", interaction.guild.id)
        await interaction.followup.send("Could not post the panel. Check the configured channels and the bot's send/embed permissions.", ephemeral=True)


tree.add_command(apply_group)


ticket_group = app_commands.Group(name="ticket", description="Manage support ticket panels")


@ticket_group.command(name="post", description="Post a configured ticket panel")
@app_commands.default_permissions(administrator=True)
async def ticket_post_command(interaction: discord.Interaction, channel: discord.TextChannel, panel_id: str = "default"):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Server administrators only.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        url = await post_ticket_panel(interaction.guild.id, channel.id, panel_id)
        await interaction.followup.send("Ticket panel posted: {}".format(url), ephemeral=True)
    except (ValueError, discord.Forbidden, discord.HTTPException):
        logger.exception("Slash command could not post ticket panel")
        await interaction.followup.send("Could not post panel. Configure it in the Krypton dashboard and check channel permissions.", ephemeral=True)


def get_or_create_ticket_panel(guild_id, panel_id):
    panel = find_ticket_panel(panel_id, guild_id)
    if panel is not None:
        return panel
    template = ticket_data.get("panels", [{}])[0]
    panel = dict(template)
    panel["types"] = [dict(item) for item in template.get("types", [])]
    panel.update(panel_id=panel_id, guild_id=guild_id, channel_id=None, message_id=None)
    ticket_data.setdefault("panels", []).append(panel)
    return panel


async def require_ticket_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure ticket panels.", ephemeral=True)
        return False
    return True


@ticket_group.command(name="configure", description="Configure a ticket panel")
@app_commands.default_permissions(administrator=True)
async def ticket_configure_command(
    interaction: discord.Interaction,
    panel_id: str = "default",
    panel_name: str = None,
    description: str = None,
    display_mode: str = None,
    dropdown_placeholder: str = None,
    open_tickets_per_member: app_commands.Range[int, 1, 20] = None,
    transcript_channel: discord.TextChannel = None,
    embed_color: str = None,
    big_image: str = None,
    small_image: str = None,
):
    if not await require_ticket_admin(interaction):
        return
    valid_modes = ("Buttons", "Dropdown menu", "Buttons with a list")
    if display_mode is not None and display_mode not in valid_modes:
        await interaction.response.send_message("Display mode must be Buttons, Dropdown menu, or Buttons with a list.", ephemeral=True)
        return
    if embed_color is not None:
        color = embed_color.strip().upper()
        if not color.startswith("#"):
            color = "#" + color
        if len(color) != 7 or any(char not in "0123456789ABCDEF" for char in color[1:]):
            await interaction.response.send_message("Embed color must be a six-digit hex color, such as `#D9383A`.", ephemeral=True)
            return
    else:
        color = None
    panel_id = "".join(char for char in panel_id.lower() if char.isalnum() or char in "_-")[:24] or "default"
    panel = get_or_create_ticket_panel(interaction.guild.id, panel_id)
    panel["guild_id"] = interaction.guild.id
    changes = {
        "panel_name": panel_name,
        "description": description,
        "display_mode": display_mode,
        "dropdown_placeholder": dropdown_placeholder,
        "open_tickets_per_member": int(open_tickets_per_member) if open_tickets_per_member is not None else None,
        "transcript_channel": transcript_channel.id if transcript_channel else None,
        "embed_color": color,
        "big_image": big_image,
        "small_image": small_image,
    }
    for key, value in changes.items():
        if value is not None:
            panel[key] = value
    save_json_file(TICKET_FILE, ticket_data)
    updated = False
    if panel.get("message_id"):
        try:
            updated = await update_ticket_panel(panel)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Could not refresh ticket panel after slash configuration")
    await interaction.response.send_message(
        "Ticket panel `{}` saved to ticket.json{}.".format(panel_id, " and the posted panel was updated" if updated else ""),
        ephemeral=True,
    )


@ticket_group.command(name="type-add", description="Add or update a ticket type")
@app_commands.default_permissions(administrator=True)
async def ticket_type_add_command(
    interaction: discord.Interaction,
    label: str,
    panel_id: str = "default",
    emoji: str = "🎟️",
    short_description: str = "",
    category: discord.CategoryChannel = None,
    support_role: discord.Role = None,
    support_role_2: discord.Role = None,
    transferable_role: discord.Role = None,
    transferable_role_2: discord.Role = None,
    welcome_message: str = "Thanks for opening a ticket. Our team will be with you shortly.",
    form_enabled: bool = False,
    transcript_channel: discord.TextChannel = None,
    ask_rating_on_close: bool = False,
):
    if not await require_ticket_admin(interaction):
        return
    label = label.strip()
    if not label or len(label) > 100:
        await interaction.response.send_message("Ticket type label must be 1–100 characters.", ephemeral=True)
        return
    panel_id = "".join(char for char in panel_id.lower() if char.isalnum() or char in "_-")[:24] or "default"
    panel = get_or_create_ticket_panel(interaction.guild.id, panel_id)
    types = panel.setdefault("types", [])
    existing = next((item for item in types if item.get("label", "").casefold() == label.casefold()), None)
    if existing is None and len(types) >= 25:
        await interaction.response.send_message("A panel can have at most 25 ticket types.", ephemeral=True)
        return
    type_id = existing.get("type_id") if existing else "".join(char.lower() if char.isalnum() else "_" for char in label).strip("_")[:32]
    if not type_id:
        type_id = "type{}".format(len(types) + 1)
    ticket_type = {
        "type_id": type_id,
        "label": label,
        "emoji": emoji[:32],
        "short_description": short_description[:100],
        "category": category.id if category else None,
        "support_roles": [role.id for role in (support_role, support_role_2) if role],
        "transferable_to_roles": [role.id for role in (transferable_role, transferable_role_2) if role],
        "welcome_message": welcome_message[:1800],
        "form_enabled": bool(form_enabled),
        "transcript_channel": transcript_channel.id if transcript_channel else None,
        "ask_rating_on_close": bool(ask_rating_on_close),
    }
    if existing:
        existing.update(ticket_type)
    else:
        types.append(ticket_type)
    save_json_file(TICKET_FILE, ticket_data)
    updated = False
    if panel.get("message_id"):
        try:
            updated = await update_ticket_panel(panel)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Could not refresh ticket panel after type update")
    await interaction.response.send_message(
        "Ticket type **{}** saved in panel `{}`{}.".format(label, panel_id, "; posted panel refreshed" if updated else ""),
        ephemeral=True,
    )


@ticket_group.command(name="type-remove", description="Remove a ticket type from a panel")
@app_commands.default_permissions(administrator=True)
async def ticket_type_remove_command(interaction: discord.Interaction, label: str, panel_id: str = "default"):
    if not await require_ticket_admin(interaction):
        return
    panel_id = "".join(char for char in panel_id.lower() if char.isalnum() or char in "_-")[:24] or "default"
    panel = find_ticket_panel(panel_id, interaction.guild.id) if interaction.guild else None
    if panel is None:
        await interaction.response.send_message("Panel `{}` was not found.".format(panel_id), ephemeral=True)
        return
    remaining = [item for item in panel.get("types", []) if item.get("label", "").casefold() != label.strip().casefold()]
    if len(remaining) == len(panel.get("types", [])):
        await interaction.response.send_message("Ticket type **{}** was not found.".format(label), ephemeral=True)
        return
    if not remaining:
        await interaction.response.send_message("A panel must keep at least one ticket type.", ephemeral=True)
        return
    panel["types"] = remaining
    save_json_file(TICKET_FILE, ticket_data)
    updated = False
    if panel.get("message_id"):
        try:
            updated = await update_ticket_panel(panel)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Could not refresh ticket panel after type removal")
    await interaction.response.send_message(
        "Ticket type **{}** removed from `{}`{}.".format(label, panel_id, "; posted panel refreshed" if updated else ""),
        ephemeral=True,
    )


@ticket_group.command(name="list", description="List configured ticket panels and types")
@app_commands.default_permissions(administrator=True)
async def ticket_list_command(interaction: discord.Interaction):
    if not await require_ticket_admin(interaction):
        return
    panels = [panel for panel in ticket_data.get("panels", [])
              if int(panel.get("guild_id") or 0) == interaction.guild.id]
    if not panels:
        await interaction.response.send_message("No ticket panels are configured for this server yet.", ephemeral=True)
        return
    lines = []
    for panel in panels:
        lines.append("**{}** (`{}`) · {} · {} open ticket(s)/member".format(
            panel.get("panel_name", "Tickets"), panel.get("panel_id", "default"),
            panel.get("display_mode", "Buttons"), panel.get("open_tickets_per_member", 1)))
        lines.extend("• {} {}".format(item.get("emoji", "🎟️"), item.get("label", "Type"))
                     for item in panel.get("types", []))
    await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)


@ticket_group.command(name="close", description="Close and delete this ticket channel")
async def ticket_close_command(interaction: discord.Interaction):
    if interaction.guild is None or interaction.channel is None:
        await interaction.response.send_message("Use this command inside an open ticket channel.", ephemeral=True)
        return
    record = ticket_data.get("tickets", {}).get(str(interaction.channel_id))
    if not record or record.get("status") != "open":
        await interaction.response.send_message("This channel is not an open tracked ticket.", ephemeral=True)
        return
    is_owner = interaction.user.id == int(record.get("owner_id", 0))
    if not is_owner and not TicketControlsView().staff_access(record, interaction.user):
        await interaction.response.send_message("Only the ticket opener or support staff can close this ticket.", ephemeral=True)
        return
    await close_ticket(interaction, record)


tree.add_command(ticket_group)


def get_review_config(guild_id):
    key = str(guild_id)
    config = reviews_data.get(key)
    if not isinstance(config, dict):
        config = {"channel_id": None, "reviews": []}
        reviews_data[key] = config
    config.setdefault("channel_id", None)
    config.setdefault("reviews", [])
    if not isinstance(config.get("reviews"), list):
        config["reviews"] = []
    return config


class ReviewDescriptionModal(discord.ui.Modal):
    def __init__(self, stars):
        super().__init__(title="Write your review")
        self.stars = int(stars)
        self.description_input = discord.ui.TextInput(
            label="Your review",
            placeholder="Share your experience with the server",
            style=discord.TextStyle.paragraph,
            min_length=1,
            max_length=2000,
            required=True,
        )
        self.add_item(self.description_input)

    async def on_submit(self, interaction):
        if interaction.guild is None:
            await interaction.response.send_message("Reviews can only be submitted in a server.", ephemeral=True)
            return
        config = get_review_config(interaction.guild.id)
        review = {
            "user_id": interaction.user.id,
            "stars": self.stars,
            "description": self.description_input.value,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": "pending",
        }
        config["reviews"].append(review)
        save_json_file(REVIEWS_FILE, reviews_data)

        channel_id = config.get("channel_id")
        channel = interaction.guild.get_channel(int(channel_id)) if channel_id else None
        if channel is None and channel_id:
            try:
                channel = await client.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException, ValueError, TypeError):
                logger.exception("Could not fetch review channel %s for guild %s", channel_id, interaction.guild.id)
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            review["status"] = "delivery_failed"
            save_json_file(REVIEWS_FILE, reviews_data)
            await interaction.response.send_message(
                "Your review was saved, but the reviews channel is unavailable. Please contact an administrator.",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="Server Review",
            description=self.description_input.value[:4000],
            color=0x0066FF,
            timestamp=datetime.now(timezone.utc),
        )
        embed.set_author(name=str(interaction.user), icon_url=interaction.user.display_avatar.url)
        embed.add_field(name="Rating", value="⭐" * self.stars, inline=False)
        try:
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            review["status"] = "posted"
            save_json_file(REVIEWS_FILE, reviews_data)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not post review in channel %s for guild %s", channel_id, interaction.guild.id)
            review["status"] = "delivery_failed"
            save_json_file(REVIEWS_FILE, reviews_data)
            await interaction.response.send_message(
                "Your review was saved, but I couldn't post it in the reviews channel. Please contact an administrator.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message("Thank you for your review!", ephemeral=True)


class ReviewRatingSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="{} star{}".format(stars, "" if stars == 1 else "s"),
                                 value=str(stars), emoji="⭐")
            for stars in range(1, 6)
        ]
        super().__init__(placeholder="Choose a 1–5 star rating", min_values=1, max_values=1,
                         options=options, custom_id="krypton_review_rating")

    async def callback(self, interaction):
        await interaction.response.send_modal(ReviewDescriptionModal(int(self.values[0])))


class ReviewRatingView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)
        self.add_item(ReviewRatingSelect())


@tree.command(name="review", description="Submit a public server review")
async def review_command(interaction: discord.Interaction):
    if interaction.guild is None:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return
    config = get_review_config(interaction.guild.id)
    if not config.get("channel_id"):
        await interaction.response.send_message("Reviews are not set up yet. Ask a server administrator to configure them.", ephemeral=True)
        return
    await interaction.response.send_message(
        "Choose a star rating to write your review:", view=ReviewRatingView(), ephemeral=True)


@tree.command(name="review-setup", description="Set the public channel for server reviews")
@app_commands.default_permissions(administrator=True)
async def review_setup_command(interaction: discord.Interaction, channel: discord.TextChannel):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure reviews.", ephemeral=True)
        return
    config = get_review_config(interaction.guild.id)
    config["channel_id"] = channel.id
    save_json_file(REVIEWS_FILE, reviews_data)
    await interaction.response.send_message("Public reviews will be posted in {}.".format(channel.mention), ephemeral=True)


def get_welcome_config(guild_id):
    config = welcome_data.get(str(guild_id))
    if config is None:
        config = {
            "enabled": False,
            "channel_id": None,
            "background_url": None,
            "message_text": "Welcome {user} to {server}!",
            "greeting": "wsp {username}",
            "border_color": "#D9383A",
        }
        welcome_data[str(guild_id)] = config
    return config


def download_welcome_background(url):
    if not url or not url.lower().startswith(("https://", "http://")):
        raise ValueError("Use a direct http or https image URL")
    request = urllib.request.Request(url, headers={"User-Agent": "KryptonWelcomeBot/1.0"})
    with urllib.request.urlopen(request, timeout=8) as response:
        content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
        if not content_type.startswith("image/"):
            raise ValueError("URL did not return an image")
        data = response.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Image is larger than 8 MB")
    image = Image.open(BytesIO(data))
    image.verify()
    return data


def _welcome_font(size, bold=False):
    filename = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    alternate = "arialbd.ttf" if bold else "arial.ttf"
    candidates = [
        filename,
        alternate,
        "/usr/share/fonts/truetype/dejavu/" + filename,
        "/usr/share/fonts/truetype/liberation2/" + ("LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf"),
        "C:/Windows/Fonts/" + alternate,
        str(Path(ImageFont.__file__).resolve().parent / "fonts" / filename),
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    # Pillow 10.1+ can provide a scalable built-in TrueType default.
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        pass
    return ImageFont.load_default()


def render_welcome_banner(member, config, background_bytes=None, avatar_bytes=None):
    width, height = 1000, 450
    if background_bytes:
        try:
            background = Image.open(BytesIO(background_bytes)).convert("RGB")
            scale = max(width / background.width, height / background.height)
            background = background.resize((int(background.width * scale), int(background.height * scale)), Image.Resampling.LANCZOS)
            left = (background.width - width) // 2
            top = (background.height - height) // 2
            background = background.crop((left, top, left + width, top + height))
        except Exception:
            logger.exception("Could not render welcome background; using fallback")
            background = Image.new("RGB", (width, height), "#24151A")
    else:
        background = Image.new("RGB", (width, height), "#24151A")
        draw = ImageDraw.Draw(background)
        for y in range(height):
            amount = y / float(height)
            draw.line((0, y, width, y), fill=(int(34 + amount * 25), int(12 + amount * 5), int(17 + amount * 18)))

    canvas = background.convert("RGBA")
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    overlay_draw.rounded_rectangle((75, 272, 925, 423), radius=28, fill=(12, 10, 16, 172), outline=(255, 255, 255, 48), width=2)
    canvas = Image.alpha_composite(canvas, overlay)

    avatar_size = 176
    try:
        avatar = Image.open(BytesIO(avatar_bytes)) if avatar_bytes else None
    except Exception:
        avatar = None
    if avatar is None:
        avatar = Image.new("RGB", (avatar_size, avatar_size), "#56404B")
        ImageDraw.Draw(avatar).text((avatar_size // 2, avatar_size // 2), "?", fill="white", font=_welcome_font(72, True), anchor="mm")
    else:
        avatar = avatar.convert("RGB").resize((avatar_size, avatar_size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (avatar_size, avatar_size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, avatar_size - 1, avatar_size - 1), fill=255)
    color = config.get("border_color", "#D9383A")
    try:
        ring_color = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, TypeError):
        ring_color = (217, 56, 58)
    x = (width - avatar_size) // 2
    y = 24
    draw = ImageDraw.Draw(canvas)
    draw.ellipse((x - 9, y - 9, x + avatar_size + 9, y + avatar_size + 9), fill=ring_color + (255,))
    canvas.paste(avatar, (x, y), mask)

    username = member.display_name
    greeting = str(config.get("greeting", "wsp {username}"))
    greeting = greeting.replace("{username}", username).replace("{user}", username).replace("{server}", member.guild.name)
    draw = ImageDraw.Draw(canvas)
    draw.text((width // 2, 316), greeting[:100], font=_welcome_font(58, True), fill="white", anchor="mm", stroke_width=2, stroke_fill="#1A1115")
    count = member.guild.member_count or len(member.guild.members)
    draw.text((width // 2, 378), "Member #{}".format(count), font=_welcome_font(40, True), fill="#F7DDE0", anchor="mm", stroke_width=1, stroke_fill="#1A1115")
    output = BytesIO()
    canvas.convert("RGB").save(output, format="PNG", optimize=True)
    output.seek(0)
    return output


def format_welcome_message(template, member):
    return (str(template or "").replace("{user}", member.mention)
            .replace("{username}", member.display_name)
            .replace("{server}", member.guild.name)
            .replace("{member_count}", str(member.guild.member_count or len(member.guild.members))))


async def send_welcome(member, preview=False):
    config = get_welcome_config(member.guild.id)
    if not preview and not config.get("enabled", False):
        return
    channel_id = config.get("channel_id")
    channel = member.guild.get_channel(int(channel_id)) if channel_id else None
    if channel is None:
        if preview:
            raise ValueError("Set a welcome channel first with /welcome channel")
        logger.warning("Welcome is enabled for guild %s but its channel is missing", member.guild.id)
        return
    background_bytes = None
    background_url = config.get("background_url")
    if background_url:
        loop = asyncio.get_event_loop()
        try:
            background_bytes = await loop.run_in_executor(None, download_welcome_background, background_url)
        except Exception:
            logger.exception("Welcome background failed for guild %s; using fallback", member.guild.id)
    try:
        avatar_bytes = await member.display_avatar.read()
    except Exception:
        logger.exception("Could not fetch avatar for welcome banner member %s", member.id)
        avatar_bytes = None
    banner = discord.File(render_welcome_banner(member, config, background_bytes, avatar_bytes), filename="welcome.png")
    message = format_welcome_message(config.get("message_text"), member)
    await channel.send(content=message or None, file=banner, allowed_mentions=discord.AllowedMentions(users=True))


welcome_group = app_commands.Group(name="welcome", description="Configure server welcome messages and banners")


async def require_welcome_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure welcome messages.", ephemeral=True)
        return False
    return True


@welcome_group.command(name="channel", description="Set the welcome message channel")
@app_commands.default_permissions(administrator=True)
async def welcome_channel_command(interaction: discord.Interaction, channel: discord.TextChannel):
    if not await require_welcome_admin(interaction):
        return
    config = get_welcome_config(interaction.guild.id)
    config["channel_id"] = channel.id
    save_json_file(WELCOME_FILE, welcome_data)
    await interaction.response.send_message("Welcome messages will go to {}.".format(channel.mention), ephemeral=True)


@welcome_group.command(name="background", description="Set or clear the welcome banner background")
@app_commands.default_permissions(administrator=True)
async def welcome_background_command(interaction: discord.Interaction, image_url: str = None, clear: bool = False):
    if not await require_welcome_admin(interaction):
        return
    if clear == bool(image_url):
        await interaction.response.send_message("Provide an image URL or set `clear` to true.", ephemeral=True)
        return
    config = get_welcome_config(interaction.guild.id)
    if clear:
        config["background_url"] = None
    else:
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(None, download_welcome_background, image_url)
        except Exception as error:
            await interaction.response.send_message("That URL is not a valid direct image: {}".format(error), ephemeral=True)
            return
        config["background_url"] = image_url
    save_json_file(WELCOME_FILE, welcome_data)
    await interaction.response.send_message("Welcome background {}.".format("cleared" if clear else "updated"), ephemeral=True)


@welcome_group.command(name="message", description="Set the text sent with welcome banners")
@app_commands.default_permissions(administrator=True)
async def welcome_message_command(interaction: discord.Interaction, text: str):
    if not await require_welcome_admin(interaction):
        return
    config = get_welcome_config(interaction.guild.id)
    config["message_text"] = text[:1500]
    save_json_file(WELCOME_FILE, welcome_data)
    await interaction.response.send_message("Welcome message saved. Placeholders: `{user}`, `{username}`, `{server}`, `{member_count}`.", ephemeral=True)


@welcome_group.command(name="style", description="Set banner greeting and border color")
@app_commands.default_permissions(administrator=True)
async def welcome_style_command(interaction: discord.Interaction, greeting: str = None, border_color: str = None):
    if not await require_welcome_admin(interaction):
        return
    config = get_welcome_config(interaction.guild.id)
    if greeting is not None:
        config["greeting"] = greeting[:100]
    if border_color is not None:
        color = border_color.strip().upper()
        if not color.startswith("#"):
            color = "#" + color
        if len(color) != 7 or any(char not in "0123456789ABCDEF" for char in color[1:]):
            await interaction.response.send_message("Border color must be a six-digit hex value, such as `#D9383A`.", ephemeral=True)
            return
        config["border_color"] = color
    save_json_file(WELCOME_FILE, welcome_data)
    await interaction.response.send_message("Welcome banner style saved.", ephemeral=True)


@welcome_group.command(name="toggle", description="Enable or disable welcome messages")
@app_commands.default_permissions(administrator=True)
async def welcome_toggle_command(interaction: discord.Interaction, enabled: bool):
    if not await require_welcome_admin(interaction):
        return
    config = get_welcome_config(interaction.guild.id)
    config["enabled"] = enabled
    save_json_file(WELCOME_FILE, welcome_data)
    await interaction.response.send_message("Welcome messages {}.".format("enabled" if enabled else "disabled"), ephemeral=True)


@welcome_group.command(name="preview", description="Preview the configured welcome banner")
@app_commands.default_permissions(administrator=True)
async def welcome_preview_command(interaction: discord.Interaction):
    if not await require_welcome_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    try:
        await send_welcome(interaction.user, preview=True)
    except (ValueError, discord.Forbidden, discord.HTTPException):
        logger.exception("Could not send welcome preview in guild %s", interaction.guild_id)
        await interaction.followup.send("Could not post the preview. Set a text channel and check bot permissions.", ephemeral=True)
        return
    await interaction.followup.send("Welcome preview posted in the configured channel.", ephemeral=True)


@welcome_group.command(name="status", description="Show welcome settings for this server")
@app_commands.default_permissions(administrator=True)
async def welcome_status_command(interaction: discord.Interaction):
    if not await require_welcome_admin(interaction):
        return
    config = get_welcome_config(interaction.guild.id)
    channel = interaction.guild.get_channel(int(config["channel_id"])) if config.get("channel_id") else None
    embed = discord.Embed(title="Welcome settings", color=0xD9383A)
    embed.add_field(name="Enabled", value="Yes" if config.get("enabled") else "No", inline=True)
    embed.add_field(name="Channel", value=channel.mention if channel else "Not set / unavailable", inline=True)
    embed.add_field(name="Background", value="Custom image" if config.get("background_url") else "Default", inline=True)
    embed.add_field(name="Message", value=(config.get("message_text") or "(empty)")[:1000], inline=False)
    embed.add_field(name="Greeting", value=config.get("greeting", "wsp {username}")[:100], inline=True)
    embed.add_field(name="Border", value=config.get("border_color", "#D9383A"), inline=True)
    await interaction.response.send_message(embed=embed, ephemeral=True)


tree.add_command(welcome_group)


@wheel_group.command(name="post", description="Post the spin wheel panel")
@app_commands.default_permissions(administrator=True)
async def wheel_post(interaction: discord.Interaction, channel: discord.TextChannel = None):
    if not await require_wheel_admin(interaction):
        return
    target = channel or interaction.channel
    if target is None or not hasattr(target, "send"):
        await interaction.response.send_message("Choose a text channel where I can post.", ephemeral=True)
        return
    try:
        panel = await target.send(
            embed=wheel_embed(), view=WheelView(),
            file=discord.File(render_wheel_image(), filename="wheel.png"),
        )
    except (discord.Forbidden, discord.HTTPException, ValueError):
        logger.exception("Could not post wheel panel in channel %s", getattr(target, "id", "unknown"))
        await interaction.response.send_message("I couldn't post the wheel panel. Check my channel permissions.", ephemeral=True)
        return
    wheel_data["guild_id"] = interaction.guild_id
    wheel_data["channel_id"] = target.id
    wheel_data["message_id"] = panel.id
    save_json_file(WHEEL_FILE, wheel_data)
    await interaction.response.send_message(f"Wheel panel posted in {target.mention}.", ephemeral=True)


@wheel_group.command(name="setup", description="Set the required role and winners channel")
@app_commands.default_permissions(administrator=True)
async def wheel_setup(interaction: discord.Interaction, allowed_role: discord.Role, winners_channel: discord.TextChannel):
    if not await require_wheel_admin(interaction):
        return
    wheel_data["guild_id"] = interaction.guild_id
    wheel_data["allowed_role_id"] = allowed_role.id
    wheel_data["winners_channel_id"] = winners_channel.id
    wheel_data["announce_channel_id"] = winners_channel.id
    save_json_file(WHEEL_FILE, wheel_data)
    await interaction.response.send_message(
        f"Wheel access requires {allowed_role.mention}; winners will be announced in {winners_channel.mention}.",
        ephemeral=True,
    )


@wheel_group.command(name="set-cooldown", description="Set the per-user spin cooldown")
@app_commands.default_permissions(administrator=True)
async def wheel_set_cooldown(interaction: discord.Interaction, hours: app_commands.Range[float, 0.01, 8760.0]):
    if not await require_wheel_admin(interaction):
        return
    wheel_data["cooldown_hours"] = float(hours)
    save_json_file(WHEEL_FILE, wheel_data)
    changed = await update_wheel_panel()
    suffix = " The active panel was updated." if changed else ""
    await interaction.response.send_message(f"Wheel cooldown set to {hours:g} hours.{suffix}", ephemeral=True)


@wheel_group.command(name="add-prize", description="Add or update a prize slice")
@app_commands.default_permissions(administrator=True)
async def wheel_add_prize(
    interaction: discord.Interaction,
    name: str,
    weight: app_commands.Range[int, 1, 100000],
    color: str = None,
    is_win: bool = False,
):
    if not await require_wheel_admin(interaction):
        return
    if not name.strip() or len(name) > 80:
        await interaction.response.send_message("Prize names must be between 1 and 80 characters.", ephemeral=True)
        return
    existing = next((item for item in wheel_data["prizes"] if item["name"].casefold() == name.casefold()), None)
    chosen_color = (color or (existing["color"] if existing else "#FF1493")).strip().upper()
    if not chosen_color.startswith("#"):
        chosen_color = "#" + chosen_color
    if len(chosen_color) != 7 or any(char not in "0123456789ABCDEF" for char in chosen_color[1:]):
        await interaction.response.send_message("Color must be a 6-digit hex value, such as `#FF1493`.", ephemeral=True)
        return
    prizes = wheel_data["prizes"]
    if existing:
        existing.update(name=name, weight=int(weight), color=chosen_color, is_win=is_win,
                        no_prize=not is_win, reward_role_id=existing.get("reward_role_id"))
    else:
        prizes.append({"name": name, "weight": int(weight), "color": chosen_color, "is_win": is_win,
                       "no_prize": not is_win, "reward_role_id": None})
    save_json_file(WHEEL_FILE, wheel_data)
    changed = await update_wheel_panel()
    suffix = " The active panel was updated." if changed else ""
    await interaction.response.send_message(f"Prize **{name}** saved with weight {weight}.{suffix}", ephemeral=True)


@wheel_group.command(name="remove-prize", description="Remove a prize slice")
@app_commands.default_permissions(administrator=True)
async def wheel_remove_prize(interaction: discord.Interaction, name: str):
    if not await require_wheel_admin(interaction):
        return
    original_count = len(wheel_data["prizes"])
    wheel_data["prizes"] = [item for item in wheel_data["prizes"] if item["name"].casefold() != name.casefold()]
    if len(wheel_data["prizes"]) == original_count:
        await interaction.response.send_message(f"No prize named **{name}** was found.", ephemeral=True)
        return
    if not wheel_data["prizes"]:
        wheel_data["prizes"] = [{"name": "Nothing", "weight": 1, "color": "#FF1493", "is_win": False,
                                 "no_prize": True, "reward_role_id": None}]
    save_json_file(WHEEL_FILE, wheel_data)
    changed = await update_wheel_panel()
    suffix = " The active panel was updated." if changed else ""
    await interaction.response.send_message(f"Prize **{name}** removed.{suffix}", ephemeral=True)


@wheel_group.command(name="list", description="Show wheel settings and prizes")
@app_commands.default_permissions(administrator=True)
async def wheel_list(interaction: discord.Interaction):
    if not await require_wheel_admin(interaction):
        return
    guild = interaction.guild
    role = guild.get_role(int(wheel_data["allowed_role_id"])) if wheel_data.get("allowed_role_id") else None
    channel = guild.get_channel(int(wheel_data["winners_channel_id"])) if wheel_data.get("winners_channel_id") else None
    prizes = "\n".join(
        f"• **{item['name']}** — weight {item['weight']}, `{item['color']}`, {'win' if item.get('is_win') else 'no win'}"
        for item in wheel_data["prizes"]
    ) or "No prizes configured."
    await interaction.response.send_message(
        f"**Allowed role:** {role.mention if role else 'Not set / deleted'}\n"
        f"**Winners channel:** {channel.mention if channel else 'Not set / deleted'}\n"
        f"**Cooldown:** {wheel_data['cooldown_hours']:g} hours\n**Prizes:**\n{prizes}",
        ephemeral=True,
    )


@wheel_group.command(name="reset-cooldown", description="Reset a member's wheel cooldown")
@app_commands.default_permissions(administrator=True)
async def wheel_reset_cooldown(interaction: discord.Interaction, user: discord.Member):
    if not await require_wheel_admin(interaction):
        return
    removed = wheel_data["cooldowns"].pop(str(user.id), None) is not None
    save_json_file(WHEEL_FILE, wheel_data)
    await interaction.response.send_message(
        f"Cleared {user.mention}'s cooldown." if removed else f"{user.mention} had no saved cooldown.",
        ephemeral=True,
    )


tree.add_command(wheel_group)


def embed_presets_for(guild_id):
    guilds = embed_data.setdefault("guilds", {})
    guild_data = guilds.setdefault(str(guild_id), {"presets": {}})
    return guild_data.setdefault("presets", {})


def normalize_embed_color(value):
    color = str(value or embed_data.get("default_color", "#0066FF")).strip().upper()
    if not color.startswith("#"):
        color = "#" + color
    if len(color) != 7 or any(char not in "0123456789ABCDEF" for char in color[1:]):
        raise ValueError("Color must be a six-digit hex value, such as #0066FF")
    return color


class EmbedMessageModal(discord.ui.Modal):
    def __init__(self, title, channel_id, color, image_url, thumbnail_url, save_as, default_message=""):
        super().__init__(title="Compose bot embed")
        self.embed_title = title
        self.channel_id = channel_id
        self.embed_color = color
        self.image_url = image_url
        self.thumbnail_url = thumbnail_url
        self.save_as = save_as
        self.body = discord.ui.TextInput(
            label="Embed message", style=discord.TextStyle.paragraph,
            placeholder="Write the message to display in the embed", max_length=4000,
            required=True, default=default_message[:4000] or None,
        )
        self.add_item(self.body)

    async def on_submit(self, interaction: discord.Interaction):
        await deliver_embed(interaction, self.body.value, self.embed_title, self.channel_id,
                            self.embed_color, self.image_url, self.thumbnail_url, self.save_as)


async def deliver_embed(interaction, message, title=None, channel_id=None, color=None,
                        image_url=None, thumbnail_url=None, save_as=None):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Embeds can only be posted in a server.", ephemeral=True)
        return
    channel = guild.get_channel(int(channel_id)) if channel_id else interaction.channel
    if channel is None or not hasattr(channel, "send"):
        await interaction.response.send_message("The selected channel is unavailable.", ephemeral=True)
        return
    try:
        color = normalize_embed_color(color)
    except ValueError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    if not message or len(message) > 4000:
        await interaction.response.send_message("Embed message must contain 1–4,000 characters.", ephemeral=True)
        return
    for image in (image_url, thumbnail_url):
        if image and not str(image).lower().startswith(("https://", "http://")):
            await interaction.response.send_message("Image URLs must start with http:// or https://.", ephemeral=True)
            return
    if save_as and len(save_as) > 50:
        await interaction.response.send_message("Preset name must be 1–50 characters.", ephemeral=True)
        return
    embed = discord.Embed(title=(title or "")[:256] or None, description=message, color=int(color[1:], 16))
    if image_url:
        embed.set_image(url=image_url)
    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)
    await interaction.response.defer(ephemeral=True)
    try:
        await channel.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not post embed to channel %s", getattr(channel, "id", "unknown"))
        await interaction.followup.send("I couldn't post there. Check my channel permissions and the image URLs.", ephemeral=True)
        return
    if save_as:
        embed_presets_for(guild.id)[save_as] = {
            "title": title or "", "message": message, "color": color,
            "channel_id": channel.id, "image_url": image_url or None,
            "thumbnail_url": thumbnail_url or None,
        }
        save_json_file(EMBED_FILE, embed_data)
    confirmation = "Embed posted in {}.".format(channel.mention)
    if save_as:
        confirmation += " Preset `{}` saved.".format(save_as)
    await interaction.followup.send(confirmation, ephemeral=True)


@tree.command(name="embed", description="Post a clean bot embed or use a saved preset")
@app_commands.default_permissions(manage_messages=True)
async def embed_command(
    interaction: discord.Interaction,
    message: str = None,
    title: str = None,
    channel: discord.TextChannel = None,
    color: str = None,
    preset: str = None,
    save_as: str = None,
    image_url: str = None,
    thumbnail_url: str = None,
):
    if interaction.guild is None or not (
        interaction.user.guild_permissions.manage_messages
        or interaction.user.guild_permissions.administrator
    ):
        await interaction.response.send_message("You need Manage Messages or Administrator permission to use /embed.", ephemeral=True)
        return
    template = {}
    if preset:
        template = embed_presets_for(interaction.guild.id).get(preset)
        if template is None:
            await interaction.response.send_message("Saved preset `{}` was not found.".format(preset), ephemeral=True)
            return
    final_message = message if message is not None else template.get("message")
    final_title = title if title is not None else template.get("title")
    final_channel = channel.id if channel else template.get("channel_id")
    final_color = color if color is not None else template.get("color", embed_data.get("default_color", "#0066FF"))
    final_image = image_url if image_url is not None else template.get("image_url")
    final_thumbnail = thumbnail_url if thumbnail_url is not None else template.get("thumbnail_url")
    if not final_message:
        await interaction.response.send_modal(EmbedMessageModal(final_title, final_channel, final_color,
                                                                 final_image, final_thumbnail, save_as))
        return
    await deliver_embed(interaction, final_message, final_title, final_channel, final_color,
                        final_image, final_thumbnail, save_as)


@embed_command.autocomplete("preset")
async def embed_preset_autocomplete(interaction: discord.Interaction, current: str):
    if interaction.guild is None:
        return []
    presets = embed_presets_for(interaction.guild.id)
    matches = [name for name in presets if current.lower() in name.lower()]
    return [app_commands.Choice(name=name[:100], value=name) for name in matches[:25]]


def get_raid_config(guild_id):
    config = raid_data.setdefault(str(guild_id), {})
    for key, value in _RAID_DEFAULTS.items():
        config.setdefault(key, value.copy() if isinstance(value, list) else value)
    return config


def raid_member_exempt(member, config):
    return (member.id in {int(value) for value in config.get("whitelisted_users", [])}
            or any(role.id in {int(value) for value in config.get("whitelisted_roles", [])} for role in member.roles))


async def post_raid_log(guild, member, reason, action, succeeded, details=None):
    config = get_raid_config(guild.id)
    channel_id = config.get("log_channel_id")
    if not channel_id:
        return
    channel = guild.get_channel(int(channel_id))
    if channel is None:
        try:
            channel = await client.fetch_channel(int(channel_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            logger.exception("Anti-raid log channel %s unavailable in guild %s", channel_id, guild.id)
            return
    embed = discord.Embed(title="Anti-raid action {}".format("applied" if succeeded else "failed"),
                          description="**Member:** {} (`{}`)\n**Reason:** {}\n**Action:** {}".format(
                              member.mention, member.id, reason, action),
                          color=discord.Color.red() if succeeded else discord.Color.orange(),
                          timestamp=datetime.now(timezone.utc))
    if details:
        embed.add_field(name="Details", value=str(details)[:1000], inline=False)
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not send anti-raid alert to channel %s", channel_id)


async def apply_raid_action(member, config, reason):
    action = config.get("action", "kick")
    try:
        if action == "kick":
            await member.kick(reason="Anti-raid: {}".format(reason))
        elif action == "ban":
            await member.ban(reason="Anti-raid: {}".format(reason), delete_message_days=0)
        elif action == "timeout":
            until = datetime.now(timezone.utc) + timedelta(minutes=int(config.get("timeout_minutes", 60)))
            await member.edit(timed_out_until=until, reason="Anti-raid: {}".format(reason))
        elif action == "quarantine_role":
            role_id = config.get("quarantine_role_id")
            role = member.guild.get_role(int(role_id)) if role_id else None
            if role is None:
                raise ValueError("Quarantine role is not configured or no longer exists")
            await member.add_roles(role, reason="Anti-raid: {}".format(reason))
        else:
            raise ValueError("Unknown configured action: {}".format(action))
        return True, None
    except (discord.Forbidden, discord.HTTPException, ValueError) as error:
        logger.warning("Anti-raid action %s failed for %s in guild %s: %s", action, member.id, member.guild.id, error)
        return False, str(error)


async def handle_raid_join(member):
    config = get_raid_config(member.guild.id)
    if not config.get("enabled") and not config.get("lockdown_active"):
        return False
    now = time.time()
    if raid_member_exempt(member, config):
        return False
    window = max(1, int(config.get("window_seconds", 10)))
    recent = [float(stamp) for stamp in config.get("recent_joins", []) if now - float(stamp) <= window]
    recent.append(now)
    config["recent_joins"] = recent[-1000:]
    age_days = max(0.0, now - member.created_at.timestamp()) / 86400.0
    reasons = []
    if len(recent) > int(config.get("max_joins", 8)):
        reasons.append("{} joins within {} seconds (limit {})".format(len(recent), window, config.get("max_joins")))
    if age_days < float(config.get("min_account_age_days", 3)):
        reasons.append("account age {:.2f} days is below the {:.2f}-day minimum".format(age_days, float(config.get("min_account_age_days", 3))))
    if config.get("default_avatar_check") and member.avatar is None:
        reasons.append("account uses the default avatar")
    if config.get("lockdown_active"):
        reasons.append("server lockdown is active")
    if not reasons:
        save_json_file(RAID_FILE, raid_data)
        return False
    config["lockdown_active"] = True
    config["raid_triggers"] = int(config.get("raid_triggers", 0)) + 1
    config["last_trigger_at"] = now
    save_json_file(RAID_FILE, raid_data)
    reason = "; ".join(reasons)
    succeeded, error = await apply_raid_action(member, config, reason)
    await post_raid_log(member.guild, member, reason, config.get("action", "kick"), succeeded, error)
    return succeeded


async def handle_raid_message(message):
    if message.guild is None or message.author.bot:
        return False
    config = get_raid_config(message.guild.id)
    if not config.get("lockdown_active"):
        return False
    member = message.author
    if not isinstance(member, discord.Member) or raid_member_exempt(member, config):
        return False
    now = time.time()
    key = (message.guild.id, member.id)
    window = max(1, int(config.get("window_seconds", 10)))
    events = [(stamp, mentions) for stamp, mentions in _raid_message_times.get(key, []) if now - stamp <= window]
    events.append((now, len(message.mentions)))
    _raid_message_times[key] = events
    message_count = len(events)
    mention_count = sum(count for stamp, count in events)
    if message_count <= int(config.get("burst_message_limit", 8)) and mention_count < int(config.get("burst_mention_limit", 5)):
        return False
    if now < _raid_punish_cooldowns.get(key, 0):
        return False
    _raid_punish_cooldowns[key] = now + 60
    try:
        await message.delete()
    except (discord.Forbidden, discord.HTTPException):
        logger.info("Could not delete anti-raid spam message %s", message.id)
    reason = "raid lockdown spam: {} messages and {} mentions in {} seconds".format(message_count, mention_count, window)
    config["spam_actions"] = int(config.get("spam_actions", 0)) + 1
    save_json_file(RAID_FILE, raid_data)
    succeeded, error = await apply_raid_action(member, config, reason)
    await post_raid_log(message.guild, member, reason, config.get("action", "kick"), succeeded, error)
    return True


antiraid_group = app_commands.Group(name="antiraid", description="Configure server raid protection")


async def require_raid_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure anti-raid protection.", ephemeral=True)
        return False
    return True


@antiraid_group.command(name="toggle", description="Enable or disable anti-raid protection")
@app_commands.default_permissions(administrator=True)
async def antiraid_toggle(interaction: discord.Interaction, enabled: bool):
    if not await require_raid_admin(interaction):
        return
    config = get_raid_config(interaction.guild.id)
    config["enabled"] = enabled
    save_json_file(RAID_FILE, raid_data)
    await interaction.response.send_message("Anti-raid protection {}.".format("enabled" if enabled else "disabled"), ephemeral=True)


@antiraid_group.command(name="thresholds", description="Set join-spike and account-age thresholds")
@app_commands.default_permissions(administrator=True)
async def antiraid_thresholds(interaction: discord.Interaction,
                              max_joins: app_commands.Range[int, 2, 1000],
                              window_seconds: app_commands.Range[int, 5, 3600],
                              min_account_age_days: app_commands.Range[int, 0, 3650]):
    if not await require_raid_admin(interaction):
        return
    config = get_raid_config(interaction.guild.id)
    config.update(max_joins=int(max_joins), window_seconds=int(window_seconds), min_account_age_days=int(min_account_age_days))
    save_json_file(RAID_FILE, raid_data)
    await interaction.response.send_message("Thresholds saved: {} joins / {} seconds; minimum account age {} days.".format(max_joins, window_seconds, min_account_age_days), ephemeral=True)


@antiraid_group.command(name="action", description="Set the anti-raid punishment")
@app_commands.default_permissions(administrator=True)
@app_commands.choices(action=[app_commands.Choice(name=value.replace("_", " ").title(), value=value)
                              for value in ("kick", "ban", "timeout", "quarantine_role")])
async def antiraid_action(interaction: discord.Interaction, action: app_commands.Choice[str],
                          duration_minutes: app_commands.Range[int, 1, 40320] = None,
                          role: discord.Role = None):
    if not await require_raid_admin(interaction):
        return
    if action.value == "quarantine_role" and role is None:
        await interaction.response.send_message("Select the quarantine role when using quarantine_role.", ephemeral=True)
        return
    config = get_raid_config(interaction.guild.id)
    config["action"] = action.value
    if duration_minutes is not None:
        config["timeout_minutes"] = int(duration_minutes)
    if action.value == "quarantine_role":
        config["quarantine_role_id"] = role.id
    save_json_file(RAID_FILE, raid_data)
    await interaction.response.send_message("Anti-raid action set to **{}**.".format(action.name), ephemeral=True)


@antiraid_group.command(name="log-channel", description="Set the raid alert log channel")
@app_commands.default_permissions(administrator=True)
async def antiraid_log_channel(interaction: discord.Interaction, channel: discord.TextChannel):
    if not await require_raid_admin(interaction):
        return
    get_raid_config(interaction.guild.id)["log_channel_id"] = channel.id
    save_json_file(RAID_FILE, raid_data)
    await interaction.response.send_message("Anti-raid alerts will be sent to {}.".format(channel.mention), ephemeral=True)


@antiraid_group.command(name="whitelist", description="Add or remove a role or member exemption")
@app_commands.default_permissions(administrator=True)
@app_commands.choices(operation=[app_commands.Choice(name="Add", value="add"), app_commands.Choice(name="Remove", value="remove")])
async def antiraid_whitelist(interaction: discord.Interaction, operation: app_commands.Choice[str],
                             role: discord.Role = None, member: discord.Member = None):
    if not await require_raid_admin(interaction):
        return
    if bool(role) == bool(member):
        await interaction.response.send_message("Choose exactly one role or member.", ephemeral=True)
        return
    config = get_raid_config(interaction.guild.id)
    key = "whitelisted_roles" if role else "whitelisted_users"
    target_id = role.id if role else member.id
    values = [int(value) for value in config.get(key, [])]
    if operation.value == "add" and target_id not in values:
        values.append(target_id)
    elif operation.value == "remove" and target_id in values:
        values.remove(target_id)
    config[key] = values
    save_json_file(RAID_FILE, raid_data)
    target = role.mention if role else member.mention
    await interaction.response.send_message("{} anti-raid whitelist for {}.".format("Updated" if operation.value == "add" else "Removed", target), ephemeral=True)


@antiraid_group.command(name="lockdown", description="Enable or disable emergency raid lockdown")
@app_commands.default_permissions(administrator=True)
@app_commands.choices(mode=[app_commands.Choice(name="Enable", value="enable"), app_commands.Choice(name="Disable", value="disable")])
async def antiraid_lockdown(interaction: discord.Interaction, mode: app_commands.Choice[str]):
    if not await require_raid_admin(interaction):
        return
    config = get_raid_config(interaction.guild.id)
    config["lockdown_active"] = mode.value == "enable"
    save_json_file(RAID_FILE, raid_data)
    await interaction.response.send_message("Anti-raid lockdown {}.".format("enabled" if config["lockdown_active"] else "disabled"), ephemeral=True)


@antiraid_group.command(name="safeguards", description="Configure default-avatar and raid spam checks")
@app_commands.default_permissions(administrator=True)
async def antiraid_safeguards(interaction: discord.Interaction, default_avatar_check: bool,
                              burst_message_limit: app_commands.Range[int, 1, 100] = 8,
                              burst_mention_limit: app_commands.Range[int, 1, 100] = 5):
    if not await require_raid_admin(interaction):
        return
    config = get_raid_config(interaction.guild.id)
    config.update(default_avatar_check=default_avatar_check, burst_message_limit=int(burst_message_limit), burst_mention_limit=int(burst_mention_limit))
    save_json_file(RAID_FILE, raid_data)
    await interaction.response.send_message("Anti-raid safeguards saved.", ephemeral=True)


@antiraid_group.command(name="status", description="Show anti-raid settings and active state")
@app_commands.default_permissions(administrator=True)
async def antiraid_status(interaction: discord.Interaction):
    if not await require_raid_admin(interaction):
        return
    config = get_raid_config(interaction.guild.id)
    embed = discord.Embed(title="Anti-raid status", color=discord.Color.red())
    embed.add_field(name="Protection", value="Enabled" if config["enabled"] else "Disabled", inline=True)
    embed.add_field(name="Lockdown", value="Active" if config["lockdown_active"] else "Inactive", inline=True)
    embed.add_field(name="Join threshold", value="{} joins / {} seconds".format(config["max_joins"], config["window_seconds"]), inline=False)
    embed.add_field(name="Minimum account age", value="{} days".format(config["min_account_age_days"]), inline=True)
    embed.add_field(name="Action", value="{}{}".format(config["action"], " ({} min)".format(config["timeout_minutes"]) if config["action"] == "timeout" else ""), inline=True)
    if config["action"] == "quarantine_role":
        embed.add_field(name="Quarantine role", value="<@&{}>".format(config["quarantine_role_id"]) if config.get("quarantine_role_id") else "Not set", inline=True)
    embed.add_field(name="Raid safeguards", value="Default avatar check: {}\nBurst limits: {} messages / {} mentions in {} seconds".format(
        "On" if config["default_avatar_check"] else "Off", config["burst_message_limit"],
        config["burst_mention_limit"], config["window_seconds"]), inline=False)
    embed.add_field(name="Log channel", value="<#{}>".format(config["log_channel_id"]) if config.get("log_channel_id") else "Not set", inline=True)
    embed.add_field(name="Whitelisted", value="{} roles · {} users".format(len(config["whitelisted_roles"]), len(config["whitelisted_users"])), inline=True)
    embed.add_field(name="Counters", value="{} raid triggers · {} spam actions".format(config["raid_triggers"], config["spam_actions"]), inline=True)
    await interaction.response.send_message(embed=embed, ephemeral=True)


tree.add_command(antiraid_group)


def get_stats_config(guild_id):
    config = stats_data.setdefault(str(guild_id), {})
    config.setdefault("enabled", False)
    config.setdefault("category_id", None)
    config.setdefault("channels", {})
    config.setdefault("labels", {})
    config.setdefault("formats", {})
    return config


def stats_count(guild, stat_type):
    if stat_type == "members":
        return guild.member_count if guild.member_count is not None else len(guild.members)
    if stat_type == "bots":
        return sum(1 for member in guild.members if member.bot)
    if stat_type == "humans":
        return sum(1 for member in guild.members if not member.bot)
    if stat_type == "online":
        return sum(1 for member in guild.members if member.status in (discord.Status.online, discord.Status.idle, discord.Status.dnd))
    if stat_type == "roles":
        return max(0, len(guild.roles) - 1)
    if stat_type == "channels":
        return sum(1 for channel in guild.channels if not isinstance(channel, discord.CategoryChannel))
    if stat_type == "boosts":
        return int(guild.premium_subscription_count or 0)
    return 0


def stats_channel_name(guild, config, stat_type):
    label = str(config.get("labels", {}).get(stat_type) or STAT_DEFAULT_LABELS[stat_type]).strip()
    count = stats_count(guild, stat_type)
    template = config.get("formats", {}).get(stat_type) or "{label}: {count}"
    try:
        name = str(template).format(label=label, count=count, value=count)
    except (KeyError, ValueError, IndexError):
        logger.warning("Invalid channel name format for guild %s stat %s", guild.id, stat_type)
        name = "{}: {}".format(label, count)
    return name.strip()[:100] or "{}: {}".format(STAT_DEFAULT_LABELS[stat_type], count)


async def update_stats_channel(guild, stat_type, wait_for_cooldown=True):
    config = get_stats_config(guild.id)
    channel_id = config.get("channels", {}).get(stat_type)
    if not channel_id:
        return False
    lock = _stats_channel_locks.setdefault(int(channel_id), asyncio.Lock())
    async with lock:
        channel = guild.get_channel(int(channel_id))
        if channel is None:
            try:
                fetched = await client.fetch_channel(int(channel_id))
                if getattr(fetched, "guild", None) and fetched.guild.id == guild.id:
                    channel = fetched
            except discord.NotFound:
                logger.info("Removing missing stats channel %s from guild %s config", channel_id, guild.id)
            except (discord.Forbidden, discord.HTTPException):
                logger.exception("Could not fetch stats channel %s in guild %s", channel_id, guild.id)
                return False
        if channel is None or not isinstance(channel, discord.VoiceChannel):
            config["channels"].pop(stat_type, None)
            config["enabled"] = bool(config["channels"])
            save_json_file(STATS_FILE, stats_data)
            return False
        desired_name = stats_channel_name(guild, config, stat_type)
        if channel.name == desired_name:
            return False
        channel_id = int(channel.id)
        elapsed = time.monotonic() - _stats_last_rename.get(channel_id, 0)
        if wait_for_cooldown and elapsed < _STATS_RENAME_COOLDOWN:
            await asyncio.sleep(_STATS_RENAME_COOLDOWN - elapsed)
            # Settings or counts may have changed while waiting for the rate limit.
            config = get_stats_config(guild.id)
            if channel_id not in [int(value) for value in config.get("channels", {}).values()]:
                return False
            desired_name = stats_channel_name(guild, config, stat_type)
            if channel.name == desired_name:
                return False
        try:
            await channel.edit(name=desired_name, reason="Refresh live server statistics")
            _stats_last_rename[channel_id] = time.monotonic()
            return True
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not rename stats channel %s in guild %s", channel_id, guild.id)
            return False


async def _stats_channel_worker(guild_id, channel_id, stat_type):
    try:
        while True:
            generation = _stats_update_generations.get(channel_id, 0)
            await asyncio.sleep(2)
            if generation != _stats_update_generations.get(channel_id, 0):
                continue
            guild = client.get_guild(guild_id)
            if guild is None:
                return
            await update_stats_channel(guild, stat_type)
            if generation == _stats_update_generations.get(channel_id, 0):
                return
    finally:
        task = _stats_update_tasks.get(channel_id)
        if task is asyncio.current_task():
            _stats_update_tasks.pop(channel_id, None)


def schedule_stats_refresh(guild, delay=True):
    config = get_stats_config(guild.id)
    if not config.get("enabled"):
        return
    for stat_type, raw_channel_id in list(config.get("channels", {}).items()):
        try:
            channel_id = int(raw_channel_id)
        except (TypeError, ValueError):
            continue
        _stats_update_generations[channel_id] = _stats_update_generations.get(channel_id, 0) + 1
        task = _stats_update_tasks.get(channel_id)
        if task is None or task.done():
            _stats_update_tasks[channel_id] = asyncio.create_task(
                _stats_channel_worker(guild.id, channel_id, stat_type)
            )


async def stats_periodic_loop():
    await client.wait_until_ready()
    while not client.is_closed():
        for guild in client.guilds:
            schedule_stats_refresh(guild)
        await asyncio.sleep(300)


stats_group = app_commands.Group(name="stats", description="Configure live server statistic channels")
STAT_TYPE_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in STAT_DEFAULT_LABELS.items()]


async def require_stats_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure live stats.", ephemeral=True)
        return False
    return True


async def get_or_create_stats_category(guild, config):
    category_id = config.get("category_id")
    category = guild.get_channel(int(category_id)) if category_id else None
    if not isinstance(category, discord.CategoryChannel):
        category = discord.utils.get(guild.categories, name="📊 Stats")
    if category is None:
        category = await guild.create_category("📊 Stats", reason="Create live server statistics")
    config["category_id"] = category.id
    return category


@stats_group.command(name="setup", description="Add or enable a live stat channel")
@app_commands.default_permissions(administrator=True)
@app_commands.choices(stat_type=STAT_TYPE_CHOICES)
async def stats_setup(interaction: discord.Interaction, stat_type: app_commands.Choice[str], label: str = None):
    if not await require_stats_admin(interaction):
        return
    guild = interaction.guild
    config = get_stats_config(guild.id)
    stat_key = stat_type.value
    if label is not None:
        label = label.strip()
        if not label or len(label) > 60:
            await interaction.response.send_message("Labels must contain 1–60 characters.", ephemeral=True)
            return
        if "{count}" in label or "{value}" in label:
            config["formats"][stat_key] = label
            config["labels"].pop(stat_key, None)
        else:
            config["labels"][stat_key] = label
            config["formats"].pop(stat_key, None)
    try:
        category = await get_or_create_stats_category(guild, config)
        channel_id = config.get("channels", {}).get(stat_key)
        channel = guild.get_channel(int(channel_id)) if channel_id else None
        bot_member = guild.me
        overwrites = {guild.default_role: discord.PermissionOverwrite(connect=False, speak=False)}
        if bot_member is not None:
            overwrites[bot_member] = discord.PermissionOverwrite(view_channel=True, connect=True, manage_channels=True)
        desired_name = stats_channel_name(guild, config, stat_key)
        if not isinstance(channel, discord.VoiceChannel):
            channel = await guild.create_voice_channel(
                desired_name, category=category, overwrites=overwrites,
                reason="Create live {} statistic".format(stat_key),
            )
        else:
            await channel.set_permissions(guild.default_role, connect=False, speak=False)
            if channel.category_id != category.id:
                await channel.edit(category=category, reason="Move statistic under the Stats category")
        config["channels"][stat_key] = channel.id
        config["enabled"] = True
        save_json_file(STATS_FILE, stats_data)
        await update_stats_channel(guild, stat_key)
    except discord.Forbidden:
        logger.exception("Missing permissions while setting up stats for guild %s", guild.id)
        await interaction.response.send_message("I need Manage Channels and permission to create the stats category and voice channels.", ephemeral=True)
        return
    except discord.HTTPException:
        logger.exception("Discord rejected stats setup for guild %s", guild.id)
        await interaction.response.send_message("Discord could not create or update that stats channel. Please try again shortly.", ephemeral=True)
        return
    await interaction.response.send_message("{} counter is active in {}.".format(stat_type.name, channel.mention), ephemeral=True)


@stats_group.command(name="remove", description="Remove a live stat channel")
@app_commands.default_permissions(administrator=True)
@app_commands.choices(stat_type=STAT_TYPE_CHOICES)
async def stats_remove(interaction: discord.Interaction, stat_type: app_commands.Choice[str]):
    if not await require_stats_admin(interaction):
        return
    guild = interaction.guild
    config = get_stats_config(guild.id)
    stat_key = stat_type.value
    channel_id = config.get("channels", {}).get(stat_key)
    if not channel_id:
        await interaction.response.send_message("That stat counter is not configured.", ephemeral=True)
        return
    channel = guild.get_channel(int(channel_id))
    if channel is None:
        try:
            fetched = await client.fetch_channel(int(channel_id))
            if getattr(fetched, "guild", None) and fetched.guild.id == guild.id:
                channel = fetched
        except discord.NotFound:
            pass
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not fetch stats channel %s before removal", channel_id)
            await interaction.response.send_message("I couldn't access that stats channel. Check bot permissions and try again.", ephemeral=True)
            return
    category_id = config.get("category_id")
    category = guild.get_channel(int(category_id)) if category_id else None
    if channel is not None:
        try:
            await channel.delete(reason="Remove live {} statistic".format(stat_key))
        except discord.NotFound:
            pass
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not delete stats channel %s", channel_id)
            await interaction.response.send_message("I could not delete that voice channel. Check my Manage Channels permission.", ephemeral=True)
            return
    config["channels"].pop(stat_key, None)
    config["labels"].pop(stat_key, None)
    config["formats"].pop(stat_key, None)
    config["enabled"] = bool(config["channels"])
    if isinstance(category, discord.CategoryChannel) and not category.channels:
        try:
            await category.delete(reason="Remove empty stats category")
            config["category_id"] = None
        except (discord.Forbidden, discord.HTTPException):
            logger.warning("Could not delete empty stats category %s", category.id, exc_info=True)
    save_json_file(STATS_FILE, stats_data)
    await interaction.response.send_message("{} counter removed.".format(stat_type.name), ephemeral=True)


@stats_group.command(name="list", description="List active live stat counters")
@app_commands.default_permissions(administrator=True)
async def stats_list(interaction: discord.Interaction):
    if not await require_stats_admin(interaction):
        return
    config = get_stats_config(interaction.guild.id)
    if not config.get("channels"):
        await interaction.response.send_message("No live stat counters are configured for this server.", ephemeral=True)
        return
    lines = []
    for stat_key, raw_channel_id in config["channels"].items():
        label = config.get("labels", {}).get(stat_key) or STAT_DEFAULT_LABELS.get(stat_key, stat_key.title())
        lines.append("**{}** — <#{}>".format(label, raw_channel_id))
    await interaction.response.send_message("**Live server stats**\n" + "\n".join(lines), ephemeral=True)


@stats_group.command(name="refresh", description="Immediately refresh all live stat channel names")
@app_commands.default_permissions(administrator=True)
async def stats_refresh(interaction: discord.Interaction):
    if not await require_stats_admin(interaction):
        return
    config = get_stats_config(interaction.guild.id)
    if not config.get("channels"):
        await interaction.response.send_message("No live stat counters are configured for this server.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    results = await asyncio.gather(*[
        update_stats_channel(interaction.guild, stat_key)
        for stat_key in list(config["channels"].keys())
    ], return_exceptions=True)
    updated = sum(1 for result in results if result is True)
    failed = sum(1 for result in results if isinstance(result, Exception))
    if failed:
        logger.error("Some live stats failed to refresh in guild %s", interaction.guild.id)
    schedule_stats_refresh(interaction.guild)
    await interaction.followup.send("Stats refresh complete: {} channel(s) renamed. Rename cooldowns are observed.".format(updated), ephemeral=True)


tree.add_command(stats_group)

def has_this_server_tag(member: discord.Member, primary_guild=_USE_MEMBER_PRIMARY_GUILD) -> bool:
    """Return whether the member currently identifies with this server's tag."""
    if primary_guild is _USE_MEMBER_PRIMARY_GUILD:
        primary_guild = getattr(member, "primary_guild", None)
    if primary_guild is None:
        return False
    identity_enabled = getattr(primary_guild, "identity_enabled", False)
    identity_guild_id = getattr(primary_guild, "identity_guild_id", None)
    if identity_guild_id is None:
        identity_guild_id = getattr(primary_guild, "id", None)
    try:
        matches_guild = int(identity_guild_id) == member.guild.id
    except (TypeError, ValueError):
        matches_guild = False
    if not identity_enabled or not matches_guild:
        return False
    config = get_tag_role_config(member.guild.id)
    configured_tag = config.get("tag_text")
    actual_tag = getattr(primary_guild, "tag", None)
    if configured_tag and actual_tag is not None:
        return str(actual_tag).casefold() == str(configured_tag).casefold()
    return True


def get_tag_role_config(guild_id):
    config = tag_role_data.setdefault(str(guild_id), {
        "enabled": True,
        "role_id": SERVER_TAG_ROLE_ID,
        "tag_text": None,
        "log_channel_id": None,
    })
    config.setdefault("enabled", True)
    config.setdefault("role_id", SERVER_TAG_ROLE_ID)
    config.setdefault("tag_text", None)
    config.setdefault("log_channel_id", None)
    return config


async def sync_tag_role(member: discord.Member, primary_guild=_USE_MEMBER_PRIMARY_GUILD):
    """Make the configured role match the member's current server tag state."""
    config = get_tag_role_config(member.guild.id)
    role_id = config.get("role_id")
    if not role_id:
        return False
    try:
        role_id = int(role_id)
    except (TypeError, ValueError):
        logger.error("Invalid tag role ID configured for guild %s: %r", member.guild.id, role_id)
        return False
    role = member.guild.get_role(role_id)
    if role is None:
        missing_key = (member.guild.id, role_id)
        if missing_key not in _missing_role_guilds:
            logger.error(
                "Cannot sync tag role for guild %s: role %s was not found",
                member.guild.id,
                role_id,
            )
            _missing_role_guilds.add(missing_key)
        return False

    should_have_role = bool(config.get("enabled")) and has_this_server_tag(member, primary_guild)
    has_role = role in member.roles
    if should_have_role == has_role:
        return False

    try:
        if should_have_role:
            await member.add_roles(role, reason="Member is using this server's tag")
            logger.info("Added tag role %s to member %s in guild %s", role.id, member.id, member.guild.id)
        else:
            await member.remove_roles(role, reason="Member no longer uses this server's tag")
            logger.info("Removed tag role %s from member %s in guild %s", role.id, member.id, member.guild.id)
        return True
    except discord.Forbidden:
        logger.error(
            "Permission denied while updating tag role %s for member %s in guild %s",
            role.id,
            member.id,
            member.guild.id,
        )
        return False
    except discord.HTTPException as error:
        logger.error(
            "Discord rejected tag role update %s for member %s in guild %s: %s",
            role.id,
            member.id,
            member.guild.id,
            error,
        )
        return False
    except Exception:
        logger.exception(
            "Unexpected error updating tag role %s for member %s in guild %s",
            role.id,
            member.id,
            member.guild.id,
        )
        return False


tagrole_group = app_commands.Group(name="tagrole", description="Configure automatic server tag roles")


async def require_tagrole_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can configure the tag role.", ephemeral=True)
        return False
    return True


async def load_tagrole_members(guild):
    try:
        await guild.chunk(cache=True)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not fetch the complete member list for tag-role sync in guild %s", guild.id)
    return list(guild.members)


@tagrole_group.command(name="set-role", description="Set the role given to members wearing this server's tag")
@app_commands.default_permissions(administrator=True)
async def tagrole_set_role(interaction: discord.Interaction, role: discord.Role):
    if not await require_tagrole_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    config = get_tag_role_config(interaction.guild.id)
    previous_role_id = config.get("role_id")
    config["role_id"] = role.id
    config.setdefault("enabled", True)
    save_json_file(TAG_ROLE_FILE, tag_role_data)
    members = await load_tagrole_members(interaction.guild)
    removed_old = 0
    if previous_role_id and int(previous_role_id) != role.id:
        previous_role = interaction.guild.get_role(int(previous_role_id))
        if previous_role is not None:
            for member in members:
                if previous_role not in member.roles:
                    continue
                try:
                    await member.remove_roles(previous_role, reason="Tag role configuration changed")
                    removed_old += 1
                except (discord.Forbidden, discord.HTTPException):
                    logger.exception("Could not remove previous tag role %s from member %s", previous_role.id, member.id)
    updated = 0
    for member in members:
        if await sync_tag_role(member):
            updated += 1
    await interaction.followup.send(
        "Tag role set to {}. Reconciled {} member(s){}.".format(
            role.mention, updated,
            "; removed the old role from {} member(s)".format(removed_old) if previous_role_id and int(previous_role_id) != role.id else "",
        ),
        ephemeral=True,
    )


@tagrole_group.command(name="toggle", description="Enable or disable automatic tag role updates")
@app_commands.default_permissions(administrator=True)
async def tagrole_toggle(interaction: discord.Interaction, enabled: bool):
    if not await require_tagrole_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    config = get_tag_role_config(interaction.guild.id)
    config["enabled"] = enabled
    save_json_file(TAG_ROLE_FILE, tag_role_data)
    updated = 0
    for member in await load_tagrole_members(interaction.guild):
        if await sync_tag_role(member):
            updated += 1
    await interaction.followup.send(
        "Tag role automation {}. Updated {} member(s).".format("enabled" if enabled else "disabled", updated),
        ephemeral=True,
    )


@tagrole_group.command(name="sync", description="Reconcile the tag role for all server members")
@app_commands.default_permissions(administrator=True)
async def tagrole_sync(interaction: discord.Interaction):
    if not await require_tagrole_admin(interaction):
        return
    await interaction.response.defer(ephemeral=True)
    members = await load_tagrole_members(interaction.guild)
    changed = 0
    for member in members:
        if await sync_tag_role(member):
            changed += 1
    await interaction.followup.send(
        "Tag-role sync complete for {} cached member(s); changed {} role assignment(s).".format(len(members), changed),
        ephemeral=True,
    )


@tagrole_group.command(name="status", description="Show tag role configuration and member count")
@app_commands.default_permissions(administrator=True)
async def tagrole_status(interaction: discord.Interaction):
    if not await require_tagrole_admin(interaction):
        return
    config = get_tag_role_config(interaction.guild.id)
    role = interaction.guild.get_role(int(config["role_id"])) if config.get("role_id") else None
    count = sum(1 for member in interaction.guild.members if role and role in member.roles)
    embed = discord.Embed(title="Server tag role", color=discord.Color.blue())
    embed.add_field(name="Enabled", value="Yes" if config.get("enabled") else "No", inline=True)
    embed.add_field(name="Role", value=role.mention if role else "Not configured / role missing", inline=True)
    embed.add_field(name="Current holders", value=str(count), inline=True)
    if config.get("tag_text"):
        embed.add_field(name="Tag text filter", value=str(config["tag_text"]), inline=True)
    await interaction.response.send_message(embed=embed, ephemeral=True)


tree.add_command(tagrole_group)


def normalize_reaction_emoji(value):
    parsed = discord.PartialEmoji.from_str(str(value).strip())
    if parsed.id is not None:
        prefix = "a" if parsed.animated else ""
        return "<{}:{}:{}>".format(prefix, parsed.name, parsed.id)
    return str(parsed)


def guild_reaction_config(guild_id, create=False):
    key = str(guild_id)
    if create:
        return reaction_role_data.setdefault(key, {})
    return reaction_role_data.get(key, {})


reactionrole_group = app_commands.Group(name="reactionrole", description="Configure emoji reaction roles")


async def require_reactionrole_manager(interaction):
    if interaction.guild is None or not (
        interaction.user.guild_permissions.administrator
        or interaction.user.guild_permissions.manage_roles
    ):
        await interaction.response.send_message("You need Manage Roles or Administrator permission to configure reaction roles.", ephemeral=True)
        return False
    return True


@reactionrole_group.command(name="add", description="Bind an emoji reaction to a role on a message")
@app_commands.default_permissions(manage_roles=True)
async def reactionrole_add(interaction: discord.Interaction, message_id: str, emoji: str,
                           role: discord.Role, channel: discord.TextChannel = None):
    if not await require_reactionrole_manager(interaction):
        return
    try:
        numeric_message_id = int(message_id.strip())
    except (AttributeError, TypeError, ValueError):
        await interaction.response.send_message("Enter a valid Discord message ID.", ephemeral=True)
        return
    target_channel = channel or interaction.channel
    if target_channel is None or not hasattr(target_channel, "fetch_message") or target_channel.guild.id != interaction.guild.id:
        await interaction.response.send_message("Choose a text channel in this server, or run the command in one.", ephemeral=True)
        return
    bot_member = interaction.guild.me
    if role.is_default() or role.managed:
        await interaction.response.send_message("Choose a normal, assignable server role.", ephemeral=True)
        return
    if bot_member is None or not bot_member.guild_permissions.manage_roles:
        await interaction.response.send_message("I need the Manage Roles permission to assign reaction roles.", ephemeral=True)
        return
    if role >= bot_member.top_role:
        await interaction.response.send_message("Move my highest role above {} before using it as a reaction role.".format(role.mention), ephemeral=True)
        return
    try:
        normalized_emoji = normalize_reaction_emoji(emoji)
    except (TypeError, ValueError):
        await interaction.response.send_message("That emoji could not be parsed. Use a Unicode emoji or a custom emoji from this server.", ephemeral=True)
        return
    try:
        message = await target_channel.fetch_message(numeric_message_id)
        await message.add_reaction(discord.PartialEmoji.from_str(normalized_emoji))
    except discord.NotFound:
        await interaction.response.send_message("I couldn't find that message in {}.".format(target_channel.mention), ephemeral=True)
        return
    except discord.Forbidden:
        await interaction.response.send_message("I need permission to read message history and add reactions in that channel.", ephemeral=True)
        return
    except discord.HTTPException:
        logger.exception("Could not add reaction-role emoji on message %s", numeric_message_id)
        await interaction.response.send_message("Discord rejected the message or emoji. Check the ID and try again.", ephemeral=True)
        return

    message_key = str(numeric_message_id)
    guild_entries = guild_reaction_config(interaction.guild.id, create=True)
    entry = guild_entries.setdefault(message_key, {"channel_id": target_channel.id, "mappings": []})
    entry["channel_id"] = target_channel.id
    mappings = entry.setdefault("mappings", [])
    existing = next((item for item in mappings if item.get("emoji") == normalized_emoji), None)
    if existing:
        existing["role_id"] = role.id
    else:
        mappings.append({"emoji": normalized_emoji, "role_id": role.id})
    save_json_file(REACTIONS_FILE, reaction_role_data)
    await interaction.response.send_message(
        "Reaction role saved: {} gives {} on [that message]({}).".format(
            normalized_emoji, role.mention, message.jump_url), ephemeral=True)


@reactionrole_group.command(name="remove", description="Remove one emoji-role binding from a message")
@app_commands.default_permissions(manage_roles=True)
async def reactionrole_remove(interaction: discord.Interaction, message_id: str, emoji: str):
    if not await require_reactionrole_manager(interaction):
        return
    try:
        numeric_message_id = int(message_id.strip())
        normalized_emoji = normalize_reaction_emoji(emoji)
    except (AttributeError, TypeError, ValueError):
        await interaction.response.send_message("Enter a valid message ID and emoji.", ephemeral=True)
        return
    guild_entries = guild_reaction_config(interaction.guild.id)
    message_key = str(numeric_message_id)
    entry = guild_entries.get(message_key)
    if not entry:
        await interaction.response.send_message("No reaction roles are configured for that message.", ephemeral=True)
        return
    mappings = entry.get("mappings", [])
    removed = next((item for item in mappings if item.get("emoji") == normalized_emoji), None)
    if removed is None:
        await interaction.response.send_message("That emoji has no role binding on this message.", ephemeral=True)
        return
    mappings.remove(removed)
    channel_id = entry.get("channel_id")
    empty_message = not mappings
    if empty_message:
        guild_entries.pop(message_key, None)
    if not guild_entries:
        reaction_role_data.pop(str(interaction.guild.id), None)
    save_json_file(REACTIONS_FILE, reaction_role_data)
    if channel_id and client.user is not None:
        target_channel = interaction.guild.get_channel(int(channel_id))
        if target_channel is not None:
            try:
                target_message = await target_channel.fetch_message(numeric_message_id)
                await target_message.remove_reaction(discord.PartialEmoji.from_str(normalized_emoji), client.user)
            except discord.NotFound:
                pass
            except (discord.Forbidden, discord.HTTPException):
                logger.info("Could not remove the bot's reaction %s from message %s", normalized_emoji, numeric_message_id)
    await interaction.response.send_message(
        "Removed {} from message {}{}.".format(
            normalized_emoji, numeric_message_id, "; the message entry was cleared" if empty_message else ""),
        ephemeral=True)


@reactionrole_group.command(name="list", description="List emoji-role bindings for a message")
@app_commands.default_permissions(manage_roles=True)
async def reactionrole_list(interaction: discord.Interaction, message_id: str):
    if not await require_reactionrole_manager(interaction):
        return
    try:
        numeric_message_id = int(message_id.strip())
    except (AttributeError, TypeError, ValueError):
        await interaction.response.send_message("Enter a valid Discord message ID.", ephemeral=True)
        return
    entry = guild_reaction_config(interaction.guild.id).get(str(numeric_message_id))
    if not entry or not entry.get("mappings"):
        await interaction.response.send_message("No reaction roles are configured for that message.", ephemeral=True)
        return
    lines = []
    for mapping in entry["mappings"]:
        role_id = mapping.get("role_id")
        role = interaction.guild.get_role(int(role_id)) if role_id else None
        lines.append("{} → {}".format(mapping.get("emoji", "❔"), role.mention if role else "Deleted role ({})".format(role_id)))
    await interaction.response.send_message("**Reaction roles for message {}**\n{}".format(numeric_message_id, "\n".join(lines)), ephemeral=True)


tree.add_command(reactionrole_group)


async def handle_raw_reaction_role(payload, added):
    if payload.guild_id is None or client.user is None or payload.user_id == client.user.id:
        return
    guild_entries = guild_reaction_config(payload.guild_id)
    entry = guild_entries.get(str(payload.message_id))
    if not entry:
        return
    try:
        if int(entry.get("channel_id", 0)) != payload.channel_id:
            return
    except (TypeError, ValueError):
        return
    try:
        normalized_emoji = normalize_reaction_emoji(payload.emoji)
    except (TypeError, ValueError):
        return
    mapping = next((item for item in entry.get("mappings", []) if item.get("emoji") == normalized_emoji), None)
    if mapping is None:
        return
    guild = client.get_guild(payload.guild_id)
    if guild is None:
        return
    member = getattr(payload, "member", None) or guild.get_member(payload.user_id)
    if member is None:
        try:
            member = await guild.fetch_member(payload.user_id)
        except discord.NotFound:
            return
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not fetch user %s for reaction-role event", payload.user_id)
            return
    if member.bot:
        return
    try:
        role = guild.get_role(int(mapping.get("role_id")))
    except (TypeError, ValueError):
        role = None
    if role is None:
        logger.warning("Reaction role %s was deleted or invalid in guild %s", mapping.get("role_id"), guild.id)
        return
    try:
        if added and role not in member.roles:
            await member.add_roles(role, reason="Reaction role {} on message {}".format(normalized_emoji, payload.message_id))
        elif not added and role in member.roles:
            await member.remove_roles(role, reason="Reaction role removed for {} on message {}".format(normalized_emoji, payload.message_id))
    except discord.NotFound:
        logger.info("Reaction role member or role disappeared during update in guild %s", guild.id)
    except discord.Forbidden:
        logger.error("Permission or role hierarchy denied reaction role %s for member %s in guild %s", role.id, member.id, guild.id)
    except discord.HTTPException:
        logger.exception("Discord rejected reaction role update for member %s in guild %s", member.id, guild.id)


def normalize_youtube_handle(handle):
    value = str(handle or "").strip()
    if value.startswith("https://www.youtube.com/"):
        value = value.split("youtube.com/", 1)[1]
    if value.startswith("https://youtube.com/"):
        value = value.split("youtube.com/", 1)[1]
    value = value.lstrip("/").lstrip("@")
    if not value or len(value) > 100 or re.search(r"[\s/?#]", value):
        raise ValueError("Enter a YouTube @handle, with or without the @ sign.")
    return "@" + value


def youtube_handle_key(handle):
    return normalize_youtube_handle(handle)[1:].casefold()


def youtube_request(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; KryptonBot/1.0; +https://www.youtube.com/)"},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read(3_000_000), response.geturl()


def fetch_youtube_upload_feed(channel_id):
    url = "https://www.youtube.com/feeds/videos.xml?channel_id={}".format(
        urllib.parse.quote(str(channel_id), safe="")
    )
    raw_xml, unused_final_url = youtube_request(url)
    root = ET.fromstring(raw_xml)
    atom_namespace = "{http://www.w3.org/2005/Atom}"
    media_namespace = "{http://www.youtube.com/xml/schemas/2015}"
    feed_title = root.findtext(atom_namespace + "title") or ""
    videos = []
    for item in root.findall(atom_namespace + "entry"):
        video_id = item.findtext(media_namespace + "videoId")
        title = item.findtext(atom_namespace + "title") or "Untitled video"
        link = item.find(atom_namespace + "link")
        video_url = link.get("href") if link is not None else None
        if video_id:
            videos.append({
                "video_id": video_id,
                "title": title,
                "url": video_url or "https://www.youtube.com/watch?v={}".format(video_id),
            })
    return feed_title, videos


def resolve_youtube_handle(handle):
    normalized = normalize_youtube_handle(handle)
    encoded_handle = urllib.parse.quote(normalized, safe="@._-")
    raw_page, final_url = youtube_request("https://www.youtube.com/{}".format(encoded_handle))
    page = raw_page.decode("utf-8", errors="replace")
    channel_id = None
    patterns = (
        r'"channelId"\s*:\s*"(UC[\w-]{22})"',
        r'"externalId"\s*:\s*"(UC[\w-]{22})"',
        r'<meta[^>]+itemprop=["\']channelId["\'][^>]+content=["\'](UC[\w-]{22})["\']',
        r'<link[^>]+href=["\']https://www\.youtube\.com/channel/(UC[\w-]{22})',
    )
    for pattern in patterns:
        match = re.search(pattern, page, re.IGNORECASE)
        if match:
            channel_id = match.group(1)
            break
    if channel_id is None:
        match = re.search(r"youtube\.com/channel/(UC[\w-]{22})", final_url)
        if match:
            channel_id = match.group(1)
    if channel_id is None:
        raise ValueError("Could not resolve that handle to a YouTube channel. Check the handle and try again.")
    feed_title, videos = fetch_youtube_upload_feed(channel_id)
    return normalized, channel_id, feed_title, videos


def youtube_guild_config(guild_id, create=False):
    key = str(guild_id)
    if create:
        config = youtube_data.setdefault(key, {})
        config.setdefault("channels", {})
        return config
    return youtube_data.get(key, {})


def normalize_youtube_ping(ping, guild):
    value = str(ping or "none").strip()
    lowered = value.casefold()
    if lowered in ("none", "", "no", "off"):
        return ""
    if lowered in ("@everyone", "@here"):
        return lowered
    match = re.fullmatch(r"<@&(\d{15,22})>", value)
    if match:
        role = guild.get_role(int(match.group(1)))
        if role is None:
            raise ValueError("That role mention does not belong to this server.")
        return role.mention
    raise ValueError("Ping must be `@everyone`, `@here`, a role mention such as `<@&123...>`, or `none`.")


youtube_group = app_commands.Group(name="youtube", description="Track YouTube uploads and post alerts")


async def require_youtube_admin(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Only server administrators can manage YouTube upload alerts.", ephemeral=True)
        return False
    return True


@youtube_group.command(name="add", description="Track a YouTube handle in a Discord channel")
@app_commands.default_permissions(administrator=True)
async def youtube_add(interaction: discord.Interaction, handle: str,
                      discord_channel: discord.TextChannel = None, ping: str = "none", message: str = None):
    if not await require_youtube_admin(interaction):
        return
    target = discord_channel or interaction.channel
    if target is None or not isinstance(target, discord.TextChannel):
        await interaction.response.send_message("Select a text channel or run this command in a text channel.", ephemeral=True)
        return
    if len(message or "") > 1800:
        await interaction.response.send_message("Custom alert messages must be 1,800 characters or fewer.", ephemeral=True)
        return
    try:
        normalized_handle = normalize_youtube_handle(handle)
        normalized_ping = normalize_youtube_ping(ping, interaction.guild)
    except ValueError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    loop = asyncio.get_event_loop()
    try:
        normalized_handle, channel_id, channel_title, videos = await loop.run_in_executor(
            None, resolve_youtube_handle, normalized_handle
        )
    except (ValueError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ET.ParseError) as error:
        logger.info("Could not add YouTube handle %s: %s", normalized_handle, error)
        await interaction.followup.send("Could not resolve that YouTube channel: {}".format(error), ephemeral=True)
        return
    key = youtube_handle_key(normalized_handle)
    guild_config = youtube_guild_config(interaction.guild.id, create=True)
    guild_config["channels"][key] = {
        "handle": normalized_handle,
        "channel_id": channel_id,
        "discord_channel_id": target.id,
        "ping_text": normalized_ping,
        "custom_message": message or "{ping} **{channel}** uploaded a new video: **{title}**\n{url}",
        # An empty string means the channel had no uploads when tracking began.
        "last_video_id": videos[0]["video_id"] if videos else "",
        "channel_title": channel_title,
    }
    save_json_file(YOUTUBE_FILE, youtube_data)
    latest_note = " Latest video saved as the starting point; it will not alert again." if videos else " No uploads were found; new uploads will be announced."
    await interaction.followup.send(
        "Now tracking **{}** in {}.{}".format(normalized_handle, target.mention, latest_note), ephemeral=True
    )


@youtube_group.command(name="set-ping", description="Change the ping for a tracked YouTube handle")
@app_commands.default_permissions(administrator=True)
async def youtube_set_ping(interaction: discord.Interaction, handle: str, ping: str):
    if not await require_youtube_admin(interaction):
        return
    try:
        key = youtube_handle_key(handle)
        ping_text = normalize_youtube_ping(ping, interaction.guild)
    except ValueError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    entry = youtube_guild_config(interaction.guild.id).get("channels", {}).get(key)
    if entry is None:
        await interaction.response.send_message("That YouTube handle is not being tracked.", ephemeral=True)
        return
    entry["ping_text"] = ping_text
    save_json_file(YOUTUBE_FILE, youtube_data)
    await interaction.response.send_message(
        "Ping for **{}** set to {}.".format(entry["handle"], ping_text or "none"),
        ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
    )


@youtube_group.command(name="set-message", description="Change the alert template for a tracked handle")
@app_commands.default_permissions(administrator=True)
async def youtube_set_message(interaction: discord.Interaction, handle: str, message: str):
    if not await require_youtube_admin(interaction):
        return
    try:
        key = youtube_handle_key(handle)
    except ValueError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    if not message.strip() or len(message) > 1800:
        await interaction.response.send_message("Message text must contain 1–1,800 characters.", ephemeral=True)
        return
    entry = youtube_guild_config(interaction.guild.id).get("channels", {}).get(key)
    if entry is None:
        await interaction.response.send_message("That YouTube handle is not being tracked.", ephemeral=True)
        return
    entry["custom_message"] = message
    save_json_file(YOUTUBE_FILE, youtube_data)
    await interaction.response.send_message("Alert message saved for **{}**. Placeholders: `{channel}`, `{handle}`, `{title}`, `{url}`, `{ping}`.".format(entry["handle"]), ephemeral=True)


@youtube_group.command(name="remove", description="Stop tracking a YouTube handle")
@app_commands.default_permissions(administrator=True)
async def youtube_remove(interaction: discord.Interaction, handle: str):
    if not await require_youtube_admin(interaction):
        return
    try:
        key = youtube_handle_key(handle)
    except ValueError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return
    guild_config = youtube_guild_config(interaction.guild.id)
    entry = guild_config.get("channels", {}).pop(key, None)
    if entry is None:
        await interaction.response.send_message("That YouTube handle is not being tracked.", ephemeral=True)
        return
    if not guild_config.get("channels"):
        youtube_data.pop(str(interaction.guild.id), None)
    save_json_file(YOUTUBE_FILE, youtube_data)
    await interaction.response.send_message("Stopped tracking **{}**.".format(entry.get("handle", handle)), ephemeral=True)


@youtube_group.command(name="list", description="List tracked YouTube channels and alert settings")
@app_commands.default_permissions(administrator=True)
async def youtube_list(interaction: discord.Interaction):
    if not await require_youtube_admin(interaction):
        return
    channels = youtube_guild_config(interaction.guild.id).get("channels", {})
    if not channels:
        await interaction.response.send_message("No YouTube channels are being tracked in this server.", ephemeral=True)
        return
    lines = []
    for entry in channels.values():
        ping_text = entry.get("ping_text") or "none"
        lines.append("**{}** → <#{}> · ping: {}".format(
            entry.get("handle", "@unknown"), entry.get("discord_channel_id", 0), ping_text))
    await interaction.response.send_message("**Tracked YouTube channels**\n" + "\n".join(lines)[:1850], ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())


tree.add_command(youtube_group)


def format_youtube_alert(entry, video):
    ping_text = entry.get("ping_text", "") or ""
    template = entry.get("custom_message") or "{ping} **{channel}** uploaded a new video: **{title}**\n{url}"
    values = {
        "channel": entry.get("channel_title") or entry.get("handle", "YouTube channel"),
        "handle": entry.get("handle", ""),
        "title": video.get("title", "Untitled video"),
        "url": video.get("url", ""),
        "ping": ping_text,
    }
    try:
        content = str(template).format(**values)
    except (KeyError, ValueError, IndexError):
        logger.warning("Invalid YouTube alert template for %s; using the default", entry.get("handle"))
        content = "{} **{}** uploaded a new video: **{}**\n{}".format(
            ping_text, values["channel"], values["title"], values["url"])
    if ping_text and ping_text not in content:
        content = "{} {}".format(ping_text, content)
    if video.get("url") and video["url"] not in content:
        content = "{}\n{}".format(content, video["url"])
    return content[:2000]


def youtube_allowed_mentions(ping_text):
    ping_text = str(ping_text or "")
    return discord.AllowedMentions(
        everyone=ping_text.casefold() in ("@everyone", "@here"),
        roles=bool(re.search(r"<@&\d{15,22}>", ping_text)),
        users=False,
        replied_user=False,
    )


async def youtube_poll_once():
    loop = asyncio.get_event_loop()
    for guild_id, guild_config in list(youtube_data.items()):
        channels = guild_config.get("channels", {}) if isinstance(guild_config, dict) else {}
        for key, snapshot in list(channels.items()):
            channel_id = snapshot.get("channel_id")
            if not channel_id:
                continue
            try:
                feed_title, videos = await loop.run_in_executor(None, fetch_youtube_upload_feed, channel_id)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ET.ParseError, OSError):
                logger.exception("Could not poll YouTube uploads for %s", snapshot.get("handle", key))
                continue
            if not videos:
                continue
            current = youtube_guild_config(guild_id).get("channels", {}).get(key)
            if current is None or current.get("channel_id") != channel_id:
                continue
            if feed_title:
                current["channel_title"] = feed_title[:-10] if feed_title.endswith(" - YouTube") else feed_title
            video_ids = [video["video_id"] for video in videos]
            last_video_id = current.get("last_video_id")
            if last_video_id is None:
                # Older or manually edited entries without a baseline should not
                # replay a backlog of videos after the next restart.
                current["last_video_id"] = videos[0]["video_id"]
                save_json_file(YOUTUBE_FILE, youtube_data)
                pending_videos = []
            elif last_video_id == "":
                pending_videos = list(reversed(videos))
            elif last_video_id in video_ids:
                newest_first = videos[:video_ids.index(last_video_id)]
                pending_videos = list(reversed(newest_first))
            else:
                # The feed only retains recent items; avoid replaying an old backlog.
                pending_videos = [videos[0]]
            if not pending_videos:
                continue
            try:
                discord_channel_id = int(current.get("discord_channel_id"))
            except (TypeError, ValueError):
                logger.error("Invalid Discord target channel for tracked YouTube handle %s", current.get("handle"))
                continue
            target = client.get_channel(discord_channel_id)
            if target is None:
                try:
                    target = await client.fetch_channel(discord_channel_id)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    logger.exception("YouTube alert target channel %s is unavailable", discord_channel_id)
                    continue
            if getattr(getattr(target, "guild", None), "id", None) != int(guild_id):
                logger.error("YouTube alert target %s is not in guild %s", discord_channel_id, guild_id)
                continue
            for video in pending_videos:
                content = format_youtube_alert(current, video)
                try:
                    await target.send(content, allowed_mentions=youtube_allowed_mentions(current.get("ping_text")))
                except (discord.Forbidden, discord.HTTPException):
                    logger.exception("Could not send YouTube upload alert for %s", current.get("handle", key))
                    break
                current["last_video_id"] = video["video_id"]
                save_json_file(YOUTUBE_FILE, youtube_data)


async def youtube_poll_loop():
    await client.wait_until_ready()
    while not client.is_closed():
        try:
            await youtube_poll_once()
        except Exception:
            logger.exception("Unexpected error during YouTube upload polling")
        await asyncio.sleep(_YOUTUBE_POLL_SECONDS)


def send_healthcheck_ping():
    request = urllib.request.Request(
        HEALTHCHECK_URL,
        headers={"User-Agent": "KryptonBot/1.0 health heartbeat"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        response.read(64)


async def healthcheck_loop():
    await client.wait_until_ready()
    loop = asyncio.get_event_loop()
    while not client.is_closed():
        if HEALTHCHECK_URL and client.is_ready():
            try:
                await loop.run_in_executor(None, send_healthcheck_ping)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
                logger.warning("Could not send the Healthchecks heartbeat", exc_info=True)
            except Exception:
                logger.exception("Unexpected Healthchecks heartbeat error")
        await asyncio.sleep(60)


def split_discord_message(message: str, limit: int = 2000) -> List[str]:
    """Split a response into Discord-sized chunks at sensible boundaries."""
    chunks = []
    remaining = message

    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = remaining.rfind(" ", 0, limit + 1)
        if split_at <= 0:
            split_at = limit

        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()

    if remaining or not chunks:
        chunks.append(remaining)
    return chunks


@tree.command(name="ask", description="Ask Nemotron a question")
async def ask(interaction: discord.Interaction, prompt: str):
    await interaction.response.defer()
    resp = await ai_client.chat.completions.create(
        model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=1024,
    )
    reply = resp.choices[0].message.content or "No response."
    for chunk in split_discord_message(reply):
        await interaction.followup.send(chunk)


sticky_group = app_commands.Group(name="sticky", description="Configure channel sticky messages")


async def require_sticky_manager(interaction):
    if interaction.guild is None or not (
        interaction.user.guild_permissions.administrator
        or interaction.user.guild_permissions.manage_messages
    ):
        await interaction.response.send_message(
            "You need Manage Messages or Administrator permission to manage sticky messages.", ephemeral=True
        )
        return False
    return True


def normalize_sticky_color(color):
    if color is None or not str(color).strip():
        return None
    value = str(color).strip().lstrip("#")
    if len(value) != 6 or any(character not in "0123456789abcdefABCDEF" for character in value):
        raise ValueError("Color must be a six-digit hex value such as #0066FF.")
    return "#" + value.upper()


def sticky_channel_from_interaction(interaction, channel):
    target = channel or interaction.channel
    if target is None or not hasattr(target, "send"):
        return None
    return target


@sticky_group.command(name="set", description="Set or update this channel's sticky message")
@app_commands.default_permissions(manage_messages=True)
async def sticky_set(interaction: discord.Interaction, message: str,
                     channel: discord.TextChannel = None, title: str = None, color: str = None):
    if not await require_sticky_manager(interaction):
        return
    target = sticky_channel_from_interaction(interaction, channel)
    if target is None:
        await interaction.response.send_message("Choose a text channel or run this command in one.", ephemeral=True)
        return
    if len(message) > (4096 if title or color else 2000):
        await interaction.response.send_message("The sticky text is too long for Discord.", ephemeral=True)
        return
    if title and len(title) > 256:
        await interaction.response.send_message("Embed titles must be 256 characters or fewer.", ephemeral=True)
        return
    try:
        normalized_color = normalize_sticky_color(color)
    except ValueError as error:
        await interaction.response.send_message(str(error), ephemeral=True)
        return

    channel_id = target.id
    if not message.strip():
        await interaction.response.send_message("Sticky message text cannot be empty.", ephemeral=True)
        return
    previous = sticky_messages.get(channel_id)
    try:
        if previous:
            await delete_sticky_post(target, previous[1])
        config = {"enabled": True, "content": message, "title": title, "color": normalized_color,
                  "last_message_id": None,
                  "cooldown_seconds": sticky_configs.get(channel_id, {}).get("cooldown_seconds", 5)}
        sticky_post = await post_sticky(target, config)
    except discord.Forbidden:
        logger.warning("Permission denied setting sticky message in channel %s", channel_id)
        await interaction.response.send_message("I need permission to send and manage messages in that channel.", ephemeral=True)
        return
    except discord.HTTPException:
        logger.exception("Failed to set sticky message in channel %s", channel_id)
        await interaction.response.send_message("I couldn't post the sticky message. Please try again later.", ephemeral=True)
        return
    sticky_configs[channel_id] = config
    sticky_messages[channel_id] = (message, sticky_post.id)
    _sticky_repost_generations[channel_id] = _sticky_repost_generations.get(channel_id, 0) + 1
    save_sticky_configs()
    await interaction.response.send_message("Sticky message set in {}.".format(target.mention), ephemeral=True)


@sticky_group.command(name="toggle", description="Enable or disable a channel's saved sticky message")
@app_commands.default_permissions(manage_messages=True)
async def sticky_toggle(interaction: discord.Interaction, enabled: bool, channel: discord.TextChannel = None):
    if not await require_sticky_manager(interaction):
        return
    target = sticky_channel_from_interaction(interaction, channel)
    if target is None:
        await interaction.response.send_message("Choose a text channel or run this command in one.", ephemeral=True)
        return
    config = sticky_configs.get(target.id)
    if config is None:
        await interaction.response.send_message("There is no saved sticky in that channel. Use `/sticky set` first.", ephemeral=True)
        return
    if enabled and not config.get("content"):
        await interaction.response.send_message("That sticky has no saved message content.", ephemeral=True)
        return
    config["enabled"] = enabled
    _sticky_repost_generations[target.id] = _sticky_repost_generations.get(target.id, 0) + 1
    if enabled and target.id not in sticky_messages:
        try:
            posted = await post_sticky(target, config)
            sticky_messages[target.id] = (config["content"], posted.id)
        except (discord.Forbidden, discord.HTTPException):
            logger.exception("Could not enable sticky message in channel %s", target.id)
            await interaction.response.send_message("I couldn't post the sticky there; check bot permissions.", ephemeral=True)
            return
    save_sticky_configs()
    await interaction.response.send_message("Sticky message {} in {}.".format("enabled" if enabled else "disabled", target.mention), ephemeral=True)


@sticky_group.command(name="remove", description="Remove a channel's sticky message")
@app_commands.default_permissions(manage_messages=True)
async def sticky_remove(interaction: discord.Interaction, channel: discord.TextChannel = None):
    if not await require_sticky_manager(interaction):
        return
    target = sticky_channel_from_interaction(interaction, channel)
    if target is None:
        await interaction.response.send_message("Choose a text channel or run this command in one.", ephemeral=True)
        return
    previous = sticky_messages.get(target.id)
    if previous:
        await delete_sticky_post(target, previous[1])
    sticky_messages.pop(target.id, None)
    sticky_configs.pop(target.id, None)
    _sticky_repost_generations[target.id] = _sticky_repost_generations.get(target.id, 0) + 1
    save_sticky_configs()
    await interaction.response.send_message("Sticky message removed from {}.".format(target.mention), ephemeral=True)


@sticky_group.command(name="status", description="Show the saved sticky message settings")
@app_commands.default_permissions(manage_messages=True)
async def sticky_status(interaction: discord.Interaction, channel: discord.TextChannel = None):
    if not await require_sticky_manager(interaction):
        return
    target = sticky_channel_from_interaction(interaction, channel)
    if target is None:
        await interaction.response.send_message("Choose a text channel or run this command in one.", ephemeral=True)
        return
    config = sticky_configs.get(target.id)
    if config is None:
        await interaction.response.send_message("No sticky message is configured in {}.".format(target.mention), ephemeral=True)
        return
    embed = discord.Embed(title="Sticky message status", color=discord.Color.blue())
    embed.add_field(name="Channel", value=target.mention, inline=True)
    embed.add_field(name="Enabled", value="Yes" if config.get("enabled") else "No", inline=True)
    embed.add_field(name="Cooldown", value="{} seconds after the latest message".format(config.get("cooldown_seconds", 5)), inline=True)
    embed.add_field(name="Title", value=config.get("title") or "None", inline=False)
    embed.add_field(name="Color", value=config.get("color") or "Default", inline=True)
    embed.add_field(name="Message", value=(config.get("content") or "")[:1000] or "None", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


tree.add_command(sticky_group)


@client.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    if await handle_raid_message(message):
        return

    sticky = sticky_configs.get(message.channel.id)
    if sticky is None or not sticky.get("enabled"):
        return
    schedule_sticky_repost(message.channel)


@client.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    await handle_raw_reaction_role(payload, True)


@client.event
async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent):
    await handle_raw_reaction_role(payload, False)


@client.event
async def on_ready():
    global _youtube_poll_task_started, _healthcheck_task_started
    if not getattr(client, "_wheel_view_registered", False):
        client.add_view(WheelView())
        client._wheel_view_registered = True
    if not getattr(client, "_ticket_views_registered", False):
        client.add_view(TicketControlsView())
        for ticket_panel in ticket_data.get("panels", []):
            try:
                if ticket_panel.get("message_id"):
                    client.add_view(TicketPanelView(ticket_panel), message_id=int(ticket_panel["message_id"]))
                else:
                    client.add_view(TicketPanelView(ticket_panel))
            except (ValueError, TypeError):
                logger.exception("Could not register persistent ticket panel view")
        client._ticket_views_registered = True
    if not getattr(client, "_apply_views_registered", False):
        for guild_id, apply_config in apply_data.items():
            message_id = apply_config.get("message_id") if isinstance(apply_config, dict) else None
            if message_id:
                try:
                    client.add_view(ApplyPanelView(int(guild_id)), message_id=int(message_id))
                except (ValueError, TypeError, discord.HTTPException):
                    logger.exception("Could not register persistent application panel for guild %s", guild_id)
        client._apply_views_registered = True
    # Keep one global command set. Older startup code copied every command to
    # each guild as well, which made Discord show duplicate entries.
    await tree.sync()
    for guild in client.guilds:
        try:
            guild_scope = discord.Object(id=guild.id)
            tree.clear_commands(guild=guild_scope)
            await tree.sync(guild=guild_scope)
        except discord.HTTPException:
            logger.exception("Could not sync slash commands to guild %s", guild.id)
    print(f"Logged in as {client.user}")
    if not getattr(client, "_stats_periodic_started", False):
        client._stats_periodic_started = True
        asyncio.create_task(stats_periodic_loop())
    if not _youtube_poll_task_started:
        _youtube_poll_task_started = True
        asyncio.create_task(youtube_poll_loop())
    if HEALTHCHECK_URL and not _healthcheck_task_started:
        _healthcheck_task_started = True
        asyncio.create_task(healthcheck_loop())
    for guild in client.guilds:
        schedule_stats_refresh(guild)
        for member in guild.members:
            await sync_tag_role(member)


@client.event
async def on_member_join(member: discord.Member):
    await handle_raid_join(member)
    schedule_stats_refresh(member.guild)
    if member.guild.get_member(member.id) is None:
        return
    await sync_tag_role(member)
    try:
        await send_welcome(member)
    except (discord.Forbidden, discord.HTTPException):
        logger.exception("Could not send welcome message for member %s in guild %s", member.id, member.guild.id)
    except Exception:
        logger.exception("Unexpected welcome banner error for member %s in guild %s", member.id, member.guild.id)


@client.event
async def on_member_remove(member: discord.Member):
    schedule_stats_refresh(member.guild)


@client.event
async def on_member_update(before: discord.Member, after: discord.Member):
    await sync_tag_role(after)


@client.event
async def on_user_update(before: discord.User, after: discord.User):
    for guild in client.guilds:
        member = guild.get_member(after.id)
        if member is not None:
            await sync_tag_role(member, getattr(after, "primary_guild", None))


client.run(DISCORD_TOKEN)
