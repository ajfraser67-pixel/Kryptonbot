Kryptonbot is a feature-rich discord bot, with many features including:
Server tag perks,
Spin the wheel,
Ticket system,
Welcome messages,
Anti-raid,
live stats,
Reaction roles,
Youtube upload alerts,
Embeds,
/ask - ask ai chatbot. 

Still early development, report bugs in the discord server and suggest new ones - live status updates in discord.

It is made in Python by human, with Claude fixing bugs.

Web panel is upcoming.

Add the bot to your server [with this Oath2 link.](https://discord.com/oauth2/authorize?client_id=1581083655202410558&scope=bot%20applications.commands&permissions=0)



Usage commands: 
General
- /ask prompt:<text> — Ask Krypton a question.
- /spin — Spin the daily wheel.
- /embed [message] [title] [channel] [color] [preset] [save_as] [image_url] [thumbnail_url] — Post an embed as Krypton. If you omit the message, a text modal opens.
Wheel
- /wheel post [channel] — Post the wheel panel; defaults to the current channel.
- /wheel setup allowed_role:<role> winners_channel:<channel> — Set the required role and win-announcement channel.
- /wheel set-cooldown hours:<number> — Set the spin cooldown.
- /wheel add-prize name:<text> weight:<number> [color] [is_win] — Add or update a prize.
- /wheel remove-prize name:<text> — Remove a prize.
- /wheel list — View wheel settings and prizes.
- /wheel reset-cooldown user:<member> — Reset a member’s cooldown.
Tickets
- /ticket configure [panel_id] [panel_name] [description] [display_mode] [dropdown_placeholder] [open_tickets_per_member] [transcript_channel] [embed_color] [big_image] [small_image] — Configure a panel. Display modes: Buttons, Dropdown menu, or Buttons with a list.
- /ticket type-add label:<text> [panel_id] [emoji] [short_description] [category] [support_role] [support_role_2] [transferable_role] [transferable_role_2] [welcome_message] [form_enabled] [transcript_channel] [ask_rating_on_close] — Add or update a ticket type.
- /ticket type-remove label:<text> [panel_id] — Remove a ticket type.
- /ticket post channel:<channel> [panel_id] — Post a configured panel.
- /ticket list — List configured panels and ticket types.
Members open tickets from the posted panel.
Welcome
- /welcome channel channel:<channel> — Choose the welcome channel.
- /welcome background [image_url] [clear] — Set the banner background or clear it with clear:true.
- /welcome message text:<text> — Set the accompanying text. Placeholders: {user}, {username}, {server}, {member_count}.
- /welcome style [greeting] [border_color] — Set the banner greeting and/or border color.
- /welcome toggle enabled:<true|false> — Enable or disable welcome messages.
- /welcome preview — Preview the configured banner.
- /welcome status — View welcome settings.
Sticky messages
- /sticky set message:<text> [channel] [title] [color] — Set a sticky; channel defaults to the current channel.
- /sticky toggle enabled:<true|false> [channel] — Enable or disable a saved sticky.
- /sticky remove [channel] — Remove a sticky and its configuration.
- /sticky status [channel] — View sticky settings.
Anti-raid
- /antiraid toggle enabled:<true|false> — Enable or disable protection.
- /antiraid thresholds max_joins:<number> window_seconds:<number> min_account_age_days:<number> — Set join and account-age thresholds.
- /antiraid action action:<kick|ban|timeout|quarantine_role> [duration_minutes] [role] — Set the response; role is required for quarantine_role.
- /antiraid log-channel channel:<channel> — Choose the alert channel.
- /antiraid whitelist operation:<add|remove> [role] [member] — Add or remove one role or member exemption; provide exactly one.
- /antiraid lockdown mode:<enable|disable> — Manually enable or disable lockdown.
- /antiraid safeguards default_avatar_check:<true|false> [burst_message_limit] [burst_mention_limit] — Configure additional checks.
- /antiraid status — View protection settings and state.
Live stats
- /stats setup stat_type:<members|bots|humans|online|roles|channels|boosts> [label] — Create or enable a locked counter channel.
- /stats remove stat_type:<stat_type> — Remove a counter.
- /stats list — List active counters.
- /stats refresh — Refresh the counter names.
Server-tag roles
- /tagrole set-role role:<role> — Set the role for members wearing this server’s tag.
- /tagrole toggle enabled:<true|false> — Enable or disable role syncing.
- /tagrole sync — Reconcile the role for server members.
- /tagrole status — View the role and its current holder count.
Reaction roles
- /reactionrole add message_id:<ID> emoji:<emoji> role:<role> [channel] — Bind a reaction to a role; channel defaults to the current channel.
- /reactionrole remove message_id:<ID> emoji:<emoji> — Remove a binding.
- /reactionrole list message_id:<ID> — List bindings on a message.
YouTube alerts
- /youtube add handle:<@handle> [discord_channel] [ping] [message] — Track a channel. Ping can be none, @everyone, @here, or a role mention.
- /youtube set-ping handle:<@handle> ping:<ping> — Change its ping.
- /youtube set-message handle:<@handle> message:<text> — Set the alert text. Placeholders: {channel}, {handle}, {title}, {url}, {ping}.
- /youtube remove handle:<@handle> — Stop tracking a channel.
- /youtube list — List tracked channels and alert settings.
